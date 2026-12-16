# Problem 2 사전 조사: 동기화 대기(spin-wait) 특화

작성 2026-11-25. 분석 메모이며 보고서 문장이 아니다.

근거 표시
- **[직접]**: 우리 코드, 바이너리, 측정으로 직접 확인함
- **[원문]**: 논문 원문을 읽고 확인함
- **[초록]**: 초록, 슬라이드, 후속 논문 서술로만 확인함
- **[추론]**: 내 해석. 검증 필요

---

## 0. 왜 이 주제인가: 우리 데이터

### gem5 Problem 1 결과 (runs.csv 평균, 4-wide)

| | 1코어 커밋 명령 | 4코어 | 8코어 | 8코어 IPC | 8코어 전력 | 8코어 ROI |
|---|---|---|---|---|---|---|
| blackscholes | 133M | 129M (−3%) | 130M (−3%) | 1.70 | 37.1 W | 4.96 ms |
| canneal | 272M | 273M (+0.3%) | 275M (+0.8%) | 0.24 | 16.1 W | 57.8 ms |
| freqmine | 1849M | 1931M (+4%) | 2053M (+11%) | 1.03 | 22.9 W | 148.6 ms |
| streamcluster | 1145M | 1263M (+10%) | **2783M (+143%)** | 1.69 | **39.0 W** | **79.5 ms** (4코어 63.7 ms) |

- 같은 일을 하는데 늘어난 커밋 명령은 동기화나 대기에 쓴 명령이다. streamcluster 8코어에서는 **커밋 명령의 59%**가 여기에 해당한다 [직접].
- 에너지(전력 × ROI)는 1코어 1.55 J, 4코어 1.65 J, **8코어 3.11 J**이다 [직접].

### 호스트 실행 측정 (i7-10700, 대체 libhooks로 ROI만 측정)

| streamcluster | 1스레드 | 4스레드 | 8스레드 |
|---|---|---|---|
| ROI 실행 시간 | 153 ms | 70 ms | 91 ms |
| ROI CPU 시간 | 0.15 s | 0.27 s | 0.68 s |
| `cond_wait` (잠든 횟수) | 0 | 112 | 273 |
| `mutex_trylock` | 0 | 8.3만 | 16만 |

- barrier는 ROI 안에서 약 **11,400번** 일어난다(스레드당 `mutex_lock` 수와 같음) [직접].
  - gem5 8코어 기준으로 barrier 사이 간격은 **약 7 µs**이고, 그 사이 스레드당 실제 일은 약 2.3 µs다 [직접 계산].
- 8스레드에서 barrier 대기는 약 9만 번인데 그중 잠든 것은 0.3%뿐이다. **나머지 대기는 전부 spin으로 끝났다** [직접].

### streamcluster의 barrier 코드 [직접: 바이너리 역어셈블]

`parsec_barrier_wait`의 대기 경로는 두 단계다.

```
b728: mov (%rsp),%rsi ; add $1,%rsi ; mov %rsi,(%rsp)   # i++ (스택 메모리의 volatile 카운터)
b734: mov 0x60(%rbx),%edi ; test ; jne -> exit           # barrier 플래그 읽기
b73b: mov (%rsp),%rcx ; cmp $0x88b7,%rcx ; jbe b728      # i <= 34999 이면 반복
b750: call pthread_mutex_trylock ; cmp $0x10(EBUSY) ; je b750   # trylock 실패하면 반복
...   pthread_cond_wait                                   # 마지막으로 잠들기
```

- 1단계: 명령 8개짜리 루프를 최대 35,000번 돈다(`SPIN_COUNTER_MAX = 350*100`). **`PAUSE` 명령이 없다.**
- 2단계: trylock을 성공할 때까지 반복한다. trylock은 lock 줄을 배타적으로 가져가려 하므로, 이 줄이 코어 사이를 오간다 [추론].
- 다른 벤치마크
  - canneal: `pthread_barrier_wait`를 스레드당 32번만 쓰고, 나머지는 lock 없는 원자적 교환(`xchg`)이다.
  - freqmine: OpenMP(libgomp)를 쓴다.
  - blackscholes: ROI 안에 동기화가 거의 없다.

### gem5에 이미 있는 것 [직접: 소스]

- x86 `MONITOR/MWAIT`가 구현되어 있다: `arch/x86/isa/decoder/two_byte_opcodes.isa`, `cpu/base.cc`의 `armMonitor`, `mwait`, `AddressMonitor::doMonitor`.
- O3의 dcache 포트가 snoop을 받다가(`LSQ::DcachePort::recvTimingSnoopReq`) 감시하던 줄이 무효화되면 `cpu->wakeup(tid)`를 부른다.
- 멈춘 스레드가 다시 활성화될 때까지의 사이클은 `quiesceCycles`에 쌓인다(`cpu/o3/cpu.cc`).
- 우리 `glue_code1.py`는 `quiesceCycles`를 McPAT의 `idle_cycles`로 넘긴다. **그래서 코어를 재우는 기법의 전력 효과가 파이프라인에 바로 반영된다.**

---

## 1. 사전지식

운영체제의 기본(뮤텍스, 세마포어, 조건 변수, 스케줄링, 컨텍스트 스위치, 시스템 콜)은 안다고 가정했다. **★ 표시**는 학부 수준을 넘는다고 보고 설명을 붙인 항목이다.

### 1.1 동기화 기법

**Barrier.** N개 스레드가 모두 도착해야 다 같이 다음 단계로 넘어가는 동기화.

**★ Centralized sense-reversing barrier.** 가장 흔한 SW barrier 구현이다. Thrifty Barrier 논문도 이 구조를 기준으로 쓴다.
- 공유 변수 두 개를 쓴다: 도착 카운터 `count`, 공유 플래그 `flag`.
- 각 스레드는 지역 변수 `local_sense`를 가진다.
- 도착하면 `local_sense`를 뒤집고 `count++`를 한다.
- 마지막 스레드가 아니면 `flag == local_sense`가 될 때까지 spin한다.
- 마지막 스레드는 `count`를 0으로 되돌리고 `flag = local_sense`로 써서 모두를 풀어 준다.
- "sense"(방향)를 매번 뒤집기 때문에, 같은 barrier를 연속으로 써도 이전 단계의 해제 신호와 섞이지 않는다.
- streamcluster의 `parsec_barrier`도 같은 구조다. 카운터는 `0x5c(%rbx)`, 단계 플래그(`is_arrival_phase`)는 `0x60(%rbx)`에 있다.

**★ Barrier imbalance (불균형).** barrier 구간마다 스레드별 일의 양이 달라서, 먼저 도착한 스레드가 기다리는 시간. Thrifty 논문은 불균형이 10% 이상인 앱을 대상으로 삼았다.

**★ Barrier interval time (BIT).** 같은 barrier의 연속된 두 번 사이의 시간(앞 barrier가 풀린 뒤 다음 barrier가 풀릴 때까지). Thrifty는 개별 대기 시간보다 이 값이 훨씬 예측하기 쉽다는 것을 보였다.

**★ Barrier stall time (BST).** 한 스레드가 한 barrier에서 기다린 시간. BST = BIT − (그 스레드의 계산 시간).

**Spin(busy-wait) vs block.**
- spin: CPU를 놓지 않고 조건을 계속 확인한다. 깨어나는 지연이 거의 없지만 CPU와 전력을 쓴다.
- block: OS에 CPU를 넘기고 잠든다(`futex` 등). 자원은 아끼지만, 잠들고 깨는 데 수 µs~수십 µs가 든다.
- 참고: 2009년 측정에서 spin 루프는 약 250사이클, pthread와 OpenMP barrier는 6,500~23,700사이클이 걸렸다 [초록].

**★ Two-phase waiting / spin-then-block / competitive spinning.**
- 정해진 시간(또는 횟수)만큼 spin하다가, 그래도 안 풀리면 block하는 전략이다.
- 이론적 근거: block 비용이 B일 때 "B만큼만 spin하고 block"하면, 미래를 아는 최적 전략 비용의 2배를 넘지 않는다(**2-competitive**). "competitive"는 온라인 알고리즘 용어로, 최적 오프라인 알고리즘 대비 최악의 비율이 상수 이하라는 뜻이다.
- Karlin 외(SOSP'91)는 이를 실측했다. 항상 block하는 전략은 섞은 전략보다 나빴고, 섞은 전략 중에는 적응형이 더 좋았다 [초록].
- 실제 구현
  - glibc `PTHREAD_MUTEX_ADAPTIVE_NP`: 몇 번 spin한 뒤 futex로 잠든다.
  - libgomp: `GOMP_SPINCOUNT`, `OMP_WAIT_POLICY`로 spin 횟수를 정한다.
  - PARSEC `parsec_barrier`: 35,000번.
- **이 전략의 spin 루프는 매번 지역 카운터를 바꾼다.** 이것이 기존 HW spin 감지가 놓치는 지점이다(2.1절).

**★ Futex (fast userspace mutex).** 경합이 없으면 사용자 공간의 원자적 연산만으로 끝나고, 경합이 있을 때만 시스템 콜로 커널 대기 큐에 들어가는 Linux의 동기화 기본 요소. 학부 OS에서 다루지 않는 경우가 많아 적어 둔다.

**Test-and-set lock (TAS) / ★ Test-and-test-and-set (TTAS).**
- TAS: 원자적 RMW(read-modify-write)로 lock을 잡으려고 계속 시도한다. 시도할 때마다 캐시 줄을 배타적으로 가져가므로 일관성 트래픽이 폭증한다.
- TTAS: 먼저 일반 load로 "풀렸는지" 보면서 자기 캐시에서 spin하고, 풀렸을 때만 RMW를 시도한다.
- streamcluster의 2단계(trylock 반복)는 TAS에 가깝다.

**★ MCS / queue lock.** 대기자마다 자기 노드를 가진 연결 리스트 lock. 각 스레드가 자기 노드의 플래그에서만 spin하므로, lock이 풀릴 때 한 코어만 무효화를 받는다. 동기화 HW 논문에서 SW 쪽 비교 대상으로 자주 나온다.

**★ Fuzzy barrier (split-phase barrier).** barrier를 "도착 알림"과 "대기" 두 지점으로 나눠서, 그 사이에 다른 스레드와 무관한 일을 하게 한다. Gupta(ASPLOS'89)가 HW로 구현했다 [초록].

### 1.2 캐시 일관성과 동기화

**MESI.** 캐시 줄 상태 네 가지: Modified, Exclusive, Shared, Invalid. 쓰려면 줄을 M/E 상태로 가져와야 하고, 이때 다른 캐시의 사본은 무효화(invalidate)된다.

**Snoop / ★ Directory.**
- snoop 방식: 일관성 요청을 모든 캐시가 엿듣는다. 우리 gem5의 classic 캐시가 이 방식에 가깝다.
- directory 방식: 줄마다 누가 가지고 있는지 기록하는 표가 있어서, 필요한 캐시에만 메시지를 보낸다. 코어가 많으면 directory를 쓴다.

**Spin과 일관성.**
- 플래그를 읽으며 spin하면 첫 번째만 miss이고, 그다음부터는 자기 L1에서 hit한다. 이때는 트래픽이 없다.
- 해제하는 스레드가 플래그에 쓰는 순간 모든 spin 코어의 사본이 무효화된다. 그러면 모든 spin 코어가 동시에 다시 읽으러 와서 트래픽이 한꺼번에 몰린다.
- **이 무효화 메시지가 "기다리던 일이 일어났다"는 신호 역할을 할 수 있다.** MWAIT, Thrifty의 외부 깨우기, Callback이 모두 이 원리를 쓴다.

**★ Coherence ping-pong.** 여러 코어가 같은 줄에 번갈아 쓰면(RMW 포함), 줄이 코어 사이를 계속 오가며 매번 수십~수백 사이클이 든다. trylock 반복이 여기에 해당한다.

**★ Silent store.** 이미 있는 값과 같은 값을 쓰는 store. 메모리 상태를 바꾸지 않는다. Li 외(TPDS'06)는 "spin 중에는 silent store만 있다"를 감지 조건으로 쓴다. x86의 실패한 `lock cmpxchg`도 원래 값을 다시 쓰므로 silent store다.

**★ Self-invalidation.** 무효화 메시지 대신 각 캐시가 특정 시점에 스스로 사본을 버리는 단순화된 일관성 방식. Callback 논문의 배경이다.

### 1.3 OoO 코어에서 spin 루프가 어떻게 실행되는가

**★ Backward control transfer (BCT).** 뒤쪽 주소로 점프하는 분기. 모든 루프에는 BCT가 하나 이상 있다. Li 외는 "같은 BCT를 다시 커밋할 때까지 상태가 바뀌지 않았는가"로 spin을 판정한다.

**spin 루프의 OoO 실행.**
- 분기 예측기는 "계속 돈다"로 예측하므로, 코어가 루프 반복 여러 개를 추측으로 동시에 진행한다. IPC가 높게 나오는 이유다(streamcluster 8코어 1.69).
- 파이프라인 전체가 계속 일하므로 전력도 일반 계산과 비슷하게 쓴다. Thrifty 논문에서는 일반 계산의 약 85%였다 [원문].

**★ Memory-order violation (machine clear).**
- OoO 코어는 load를 앞당겨 실행한다. 실행된 load의 주소가 커밋 전에 다른 코어에 의해 무효화되면, 메모리 순서(x86 TSO)를 지키기 위해 그 load 이후를 모두 버리고 다시 실행한다.
- spin 루프는 같은 플래그를 많이 앞당겨 읽어 두므로, 플래그가 바뀌는 순간 큰 squash가 일어나 루프 탈출이 늦어진다.
- gem5에서는 `LSQUnit::checkSnoop`이 이 처리를 한다 [직접].

**★ x86 `PAUSE`.**
- spin 루프에 넣는 힌트 명령. 추측 실행을 줄여 위의 machine clear를 피하고 전력을 줄인다 [초록].
- 지연은 Skylake부터 약 10사이클에서 최대 140사이클로 늘었다. Intel은 "전력 절감 기회"를 이유로 들었다 [초록].
- **SW가 직접 넣어야 한다.** streamcluster의 spin에는 없다 [직접].

### 1.4 전력 관리

**Dynamic vs leakage(static) power.**
- dynamic: 트랜지스터가 스위칭할 때 쓰는 전력. 활동량 × 정전용량 × 전압² × 주파수에 비례한다.
- leakage: 전원만 켜져 있으면 새는 전력. 온도가 오르면 커진다. McPAT는 두 값을 따로 계산한다.

**★ Clock gating.** 클록을 끊어 스위칭을 멈춘다. dynamic 전력은 거의 0이 되지만 leakage는 그대로다. 몇 사이클이면 켜고 끌 수 있다.

**★ Power gating.** 전원 자체를 끊는다(sleep transistor). leakage까지 줄지만, 상태를 보존하려면 저장 또는 복구가 필요하고 켜는 데 수 µs~수십 µs가 걸린다.

**★ Break-even time.** 저전력 상태에 들어갔다 나오는 데 드는 에너지와 지연을 상쇄하려면 최소한 그 시간 이상 머물러야 한다는 기준. 대기 시간이 이보다 짧으면 오히려 손해다. Thrifty의 "조건부 sleep"이 바로 이 판단이다.

**★ C-state (ACPI).** 코어의 유휴 상태 등급. C0는 실행 중이고, C1(HLT)이 가장 얕고, C6처럼 숫자가 클수록 깊다. 깊을수록 절감이 크고 깨어나는 지연이 길다.
- Intel C0.1/C0.2: `UMWAIT`/`TPAUSE`로 들어가는 C0 안의 얕은 상태다. 깨어나는 지연은 0.2~1 µs로 측정됐다 [초록].
- Thrifty 논문: 깊은 sleep 상태의 전환 지연은 보통 수십 µs라고 했다 [원문].

**★ DVFS (dynamic voltage and frequency scaling).** 전압과 주파수를 함께 낮춰 전력을 줄인다(전력은 대략 V²f에 비례). 전환에 µs 단위 시간이 걸리고, 코어별 DVFS는 전압 레귤레이터가 코어마다 있어야 한다.

**★ MONITOR/MWAIT (x86), WFE/SEV (ARM), Zawrs (RISC-V).** "이 주소가 바뀔 때까지 재워 달라"는 명령들.
- x86 `MONITOR addr` → `MWAIT`: 감시하던 줄에 쓰기(무효화)가 오면 깨어난다. 원래는 커널 전용이고, `UMWAIT`/`TPAUSE`(WAITPKG)가 사용자 수준 버전이다.
- ARM `WFE`는 이벤트가 올 때까지 대기하고, `SEV`가 이벤트를 보낸다.
- RISC-V Zawrs(2023 비준): `LR`로 reservation을 잡은 뒤 `WRS.NTO`/`WRS.STO`로 그 위치에 store가 올 때까지 대기한다. Linux spinlock에 적용된 패치에서 selftest가 16초에서 0.25초로 줄었다는 보고가 있다 [초록].
- **공통점: 모두 SW가 명시적으로 써야 한다.**

**★ PAUSE-loop exiting (Intel PLE) / Pause filter (AMD).**
- 가상화 HW 기능이다. 게스트 vCPU가 `PAUSE`를 일정 시간(Intel, 사이클 기준) 또는 일정 횟수(AMD, PAUSE 수 기준) 넘게 실행하면 VM exit을 일으킨다 [초록].
- 목적은 **lock-holder preemption**(lock을 쥔 vCPU가 스케줄에서 밀려나서 다른 vCPU들이 헛되이 spin하는 문제) 완화다.
- **상용 HW의 spin 감지 사례**지만 `PAUSE`가 있어야 동작한다.

### 1.5 임계 스레드 (critical thread)

**★ Critical thread.** 병렬 구간에서 가장 늦게 끝나는 스레드. 전체 시간은 이 스레드가 정한다.

**★ Thread criticality.** 스레드별로 "다른 스레드를 얼마나 기다리게 하는가"를 나타내는 지표.
- Bhattacharjee & Martonosi(ISCA'09): 캐시 miss 수로 임계 스레드를 예측했다(정확도 93%) [초록].
- Du Bois 외(ISCA'13): "criticality stack"은 실행 시간을 스레드별 임계 기여도로 나눠 보인다 [초록].

**★ Thread waiting cycles (TWC).** BIS(ASPLOS'12)에서, 특정 병목 때문에 다른 스레드들이 기다린 사이클의 합. 가속할 병목을 고르는 기준이다 [초록].

### 1.6 추측 동기화

**★ SLE (speculative lock elision) / ★ HTM (hardware transactional memory).**
- lock 획득을 실제로 하지 않고, critical section을 추측으로 실행한다. 다른 스레드와 충돌이 없으면 그대로 커밋하고, 있으면 되돌린 뒤 lock을 잡는다.
- Intel TSX가 상용 구현이지만, 성공을 보장하지 않아 SW fallback이 필요하다 [초록].
- **lock에는 적용되지만 barrier에는 적용되지 않는다.**

### 1.7 gem5와 McPAT 용어

- **quiesce / suspend**: gem5에서 스레드 컨텍스트를 멈춘 상태. O3는 tick을 멈추고, 다시 깨울 때 멈춰 있던 사이클을 `quiesceCycles`에 더한다. x86 `HLT`와 `MWAIT`가 이 상태를 쓴다.
- **idle_cycles / busy_cycles (McPAT)**: McPAT는 busy 사이클과 활동 통계(접근 수)로 runtime dynamic 전력을 계산한다. idle 사이클에는 leakage만 남는다(McPAT 기본 모델은 power gating이 없다고 봄) [추론, McPAT 버전별 확인 필요].
- **runtime dynamic**: 실제 활동량을 반영한 동적 전력. 이에 비해 peak dynamic은 최대 활동 기준이다.

### 1.8 용어 정의 요약

| 용어 | 정의 |
|---|---|
| spin / busy-wait | CPU를 놓지 않고 조건을 반복 확인하며 기다림 |
| two-phase waiting | 정해진 만큼 spin하고 그래도 안 되면 block |
| competitive spinning | block 비용만큼 spin하면 최적 대비 2배 이내라는 온라인 알고리즘 결과에 기반한 spin-then-block |
| sense-reversing barrier | 단계마다 방향 플래그를 뒤집어 재사용하는 중앙 집중형 barrier |
| barrier imbalance | 먼저 도착한 스레드가 기다린 비율 |
| BIT / BST | barrier 간격 / 한 스레드의 대기 시간 |
| BCT | 뒤로 가는 분기, 루프를 만드는 명령 |
| silent store | 기존과 같은 값을 쓰는 store |
| coherence ping-pong | 한 줄을 여러 코어가 번갈아 써서 줄이 계속 오가는 현상 |
| memory-order machine clear | 앞당겨 실행한 load의 줄이 무효화돼 파이프라인을 비우는 일 |
| PAUSE | x86 spin 힌트. 추측과 전력을 줄임 |
| MONITOR/MWAIT, UMWAIT, WFE, Zawrs | 주소가 바뀔 때까지 코어를 재우는 명령 |
| PLE / Pause filter | PAUSE가 많이 실행되면 VM exit을 일으키는 가상화 HW |
| clock gating / power gating | 클록 차단(dynamic 0) / 전원 차단(leakage도 감소) |
| break-even time | 저전력 상태 전환 비용을 상쇄하는 최소 체류 시간 |
| C-state | 코어 유휴 상태 등급 |
| DVFS | 전압과 주파수를 함께 조정 |
| critical thread | 가장 늦게 끝나 전체 시간을 정하는 스레드 |
| lock-holder preemption | lock을 쥔 스레드가 밀려나 대기자들이 헛되이 spin하는 문제 |
| SLE / HTM | lock을 생략하고 추측 실행, 충돌 시 되돌림 |
| futex | 경합 시에만 커널로 들어가는 Linux 동기화 기본 요소 |

---

## 2. 선행연구 분석

### 2.1 대기 중 전력을 줄이는 연구

#### Thrifty Barrier (Li, Martínez, Huang, HPCA'04) [원문]

- **구성**: HW-SW 협력 방식이다. barrier 라이브러리에 예측 코드와 `sleep()` 호출을 넣고, 캐시 컨트롤러에 작은 깨우기 로직을 더한다.
- **예측**
  - barrier PC로 찾는 last-value 예측으로 BIT를 예측하고, 거기서 자기 계산 시간을 빼서 BST를 구한다.
  - 같은 barrier의 BIT가 BST보다 훨씬 안정적이라는 관찰에 기반한다.
  - SPMD 코드를 가정한다.
- **상태 선택**: 예측한 대기 시간에 맞는 가장 깊은 sleep 상태를 고른다(Halt + 더 깊은 두 상태). 전환 지연은 "보통 수십 µs"라고 했다.
- **깨우기**
  - 외부 깨우기: 캐시 컨트롤러가 플래그 주소와 목표 값을 받아 감시하다가, 무효화가 오면 깨운다. 저전력 상태의 캐시는 일관성 요청에 응답하지 못할 수 있어서 이 로직을 추가했다.
  - 내부 깨우기: 예측한 대기 시간으로 타이머를 맞춰 미리 깨운다.
  - 둘을 합친 hybrid wake-up을 쓰고, 먼저 오는 쪽이 다른 쪽을 취소한다.
  - 깨어난 뒤에는 남은 spin 루프에서 플래그를 다시 확인한다(가짜 깨우기 대비).
- **보호 장치**: 늦게 깨는 정도가 BIT의 10%를 넘으면 그 barrier와 스레드에 대해 예측을 끈다. 컨텍스트 스위치나 I/O로 BIT가 튀면 갱신하지 않는다.
- **평가**: 64노드 CC-NUMA, 6-issue OoO, SPLASH-2. 불균형 10% 이상인 앱 5개에서 에너지 약 17% 감소, 성능 손실 약 2%. Halt만 쓰면 11%.
- **한계**
  1. barrier 라이브러리를 고쳐야 한다(`sleep()` 호출, 예측 코드). 기존 바이너리(우리 PARSEC의 `parsec_barrier`, libgomp)에는 그대로 쓸 수 없다 [원문 + 추론].
  2. **자주 불리고 간격이 크게 흔들리는 barrier에서 실패한다.** Ocean에서 last-value 예측이 틀려 너무 깊은 상태를 고르면, 외부 깨우기로 전환 지연과 dirty 데이터 flush 비용이 그대로 드러났다 [원문]. **우리 streamcluster는 µs 단위 barrier가 1만 번 이상**이라 이 실패 조건에 가깝다 [추론].
  3. 깊은 sleep 상태의 전환 지연(수십 µs)이 우리 barrier 간격(약 7 µs)보다 길다. Halt처럼 얕은 상태만 쓸 수 있다 [추론].

#### Spin Detection Hardware (Li, Lebeck, Sorin, TPDS'06) [원문]

- **감지 조건**
  - Spin Condition 1: 같은 BCT를 두 번 커밋하는 사이에 스레드의 관찰 가능한 상태(레지스터 + 접근한 메모리)가 같아야 한다.
  - Spin Condition 2: 그 사이에 다른 스레드가 그 상태를 바꾸지 않았어야 한다.
- **HW 구성** (커밋 단계 뒤에 있어 사이클 시간에 영향 없음)
  - **SDT (spin detection table)**: 최근 BCT PC 16개. 중첩 루프를 처리한다.
  - **RUB (register update buffer)**: 반복 동안 바뀐 레지스터와 원래 값. 64엔트리. 같은 값으로 돌아오면 지운다.
  - **non-silent store 감지**: ECC를 이용한 store 검증 방식(Lepak & Lipasti). non-silent store가 커밋되면 SDT를 비운다.
- **응용**
  - spin-then-yield: N번 반복하면 인터럽트로 OS가 그 스레드를 양보시킨다.
  - 저전력 모드: 반복 3번째 BCT에서 전환한다. LAC(load address CAM)로 루프가 읽는 주소를 추적하고, 그 주소가 무효화되면 깨어난다. 전환 직전에 무효화가 이미 도착하는 경쟁 상황은 load 발행 시각과 무효화 시각을 비교하는 `recv_invalidate` 비트로 처리한다.
- **평가**: Simics(SPARC), SPEC OMP, SPLASH-2, 상용 서버, 16코어. **전력 모델 없이** 저전력 모드에 머문 시간 비율만 보고했다: Fma3d 52%, Water-Spatial 39%, 웹 서버 57%, Java 서버 13%.
- **한계**
  1. **카운터를 늘리는 2단계 대기 루프를 감지하지 못한다고 저자들이 직접 밝혔다**: "a thread may spin for a while and then block. During each spin loop iteration, the thread typically increments a counter until it exceeds some threshold. Thus, Spin Condition 1 is violated."
  2. 저자들은 그런 spin이 짧게 설정되므로 놓쳐도 영향이 작다고 가정했다. **우리 streamcluster에서는 barrier 간격이 spin 한도보다 짧아서, 대기의 99.7%가 바로 그 카운터 루프에서 끝난다** [직접]. 이 가정이 깨지는 실제 사례다.
  3. 전력과 에너지를 실제로 계산하지 않았다(시간 비율만 보고).
  4. 어떤 무효화든 오면 저전력 모드 진입을 포기하는 보수적인 구현이다. 저자들은 "더 정밀한 구현은 루프에서 보이는 주소만 감시해야 한다"고 적었다 [원문].

#### PAUSE-loop exiting (Intel) / Pause filter (AMD) [초록]

- 상용 HW의 spin 감지다. `PAUSE`의 빈도로 판단해 VM exit을 일으킨다.
- 한계: `PAUSE`가 없는 루프(우리 경우)는 감지하지 못하고, 가상화 환경 전용이다.

#### MONITOR/MWAIT, UMWAIT/TPAUSE, ARM WFE, RISC-V Zawrs [초록]

- ISA 수준의 "주소가 바뀔 때까지 대기" 명령이다. 깨어나는 지연이 짧다(C0.2 기준 0.2~1 µs).
- 한계: **SW가 명시적으로 사용해야 한다.** 기존 바이너리와 라이브러리의 카운터 spin은 혜택을 받지 못한다. Linux 커널은 일부 경로(spinlock, `smp_cond_load`)에 적용하는 중이다.

#### C-Lock (Kim 외, IEEE TC'14) [초록]

- lock과 TM을 결합해 진짜 데이터 충돌에서만 기다리게 하고, 막힌 코어의 클록을 끈다. 기준 대비 EDP를 최대 1.94배 개선했다.
- 한계: 새 동기화 기본 요소가 필요해 SW 변경이 필요하다. 임베디드 대상이다.

#### spin 코어 주파수만 낮추기 (Wisconsin 학위논문) [초록]

- spin하는 코어의 주파수를 낮춰 전력을 아낀다.
- 한계: 주파수 전환 지연과 코어별 클록 도메인이 필요하다.

### 2.2 동기화 자체를 빠르게 하는 연구

| 연구 | 핵심 | 한계 |
|---|---|---|
| **Barrier filter** (Sampson, MICRO'06) [초록] | 도착한 스레드의 캐시 줄 요청을 모두 도착할 때까지 붙잡아 두는 HW barrier. 미세한 데이터 병렬성을 노림 | 전용 barrier 호출로 SW를 바꿔야 함. 특수 HW가 설계를 복잡하게 함 [특허] |
| **Fujitsu A64FX HW barrier** [초록] | 상용 HW barrier. 12코어 그룹(CMG) 안에서 약 250 ns로 GCC OpenMP SW barrier보다 약 5배 빠름 | CMG 밖은 SW barrier. 스레드를 코어에 고정해야 함. 커널 드라이버와 런타임 지원 필요 |
| **Fuzzy barrier** (Gupta, ASPLOS'89) [초록] | 도착 알림과 대기를 분리해 그 사이에 일을 함 | 컴파일러나 프로그래머가 코드를 재배치해야 함 |
| **SSB, LCU, MiSAR** (MiSAR: Liang & Prvulovic, ISCA'15) [초록] | 분산 동기화 가속기. SSB와 LCU는 lock만, MiSAR는 lock, barrier, 조건 변수 모두 지원(ISA 확장 7개) | ISA 확장 필요. 자원이 넘치면 SW로 fallback |
| **Callback** (Ros & Kaxiras, ISCA'15) [초록] | spin 대기만을 위한 몇 엔트리짜리 directory. 읽기가 "콜백"을 등록하고 이후 쓰기가 그것을 채움. 트래픽 약 25% 감소 | self-invalidation 일관성 프로토콜이 전제. 우리 classic 캐시와는 맞지 않음 |

### 2.3 임계 스레드를 가속하는 연구

| 연구 | 핵심 | 한계 |
|---|---|---|
| **Meeting points** (Cai, PACT'08) [초록] | 임계 스레드는 최고 주파수로, 나머지는 DVFS로 낮춤 | 코어별 DVFS 필요. µs 단위 barrier는 따라가지 못함 [추론] |
| **Thread criticality predictors** (Bhattacharjee & Martonosi, ISCA'09) [초록] | 캐시 miss 수로 임계 스레드를 93% 정확도로 예측. TBB 작업 훔치기 13~32% 향상, barrier 앱 에너지 15% 감소 | 같음 |
| **ACS** (ASPLOS'09) / **BIS** (ASPLOS'12) / **UBA** (ISCA'13) [초록] | 병목(critical section, barrier, 느린 파이프라인 단계)을 큰 코어에서 실행. TWC가 큰 것부터 | 비대칭 멀티코어 전제. 가속이 오히려 에너지 효율을 떨어뜨릴 수 있음 [후속] |
| **Criticality stacks** (Du Bois, ISCA'13) [초록] | 스레드별 임계 기여도를 작은 HW로 온라인 계산 | 분석 도구 성격. 직접 개선 기법은 아님 |

### 2.4 추측 동기화

- **SLE** (Rajwar & Goodman, MICRO'01), **TLR** (ASPLOS'02), **Intel TSX/HLE** [초록]: lock을 생략하고 추측 실행한다.
- 한계: 성공 보장이 없어 fallback이 필요하다. **barrier에는 적용되지 않는다.** 우리 데이터의 문제(barrier 대기)와 맞지 않는다.

### 2.5 SW 정책 쪽 배경

- **Karlin 외** (SOSP'91) [초록]: 섞은 spin-block 전략이 항상 block보다 좋고, 적응형이 더 좋다.
- **Skylake PAUSE 지연 증가** [초록]: HW 업체도 spin 루프의 전력을 줄이려고 명령 의미를 바꿨다. 그 결과 고정 횟수 spin 루프는 시간이 10배 길어졌다. **"SW가 정한 spin 횟수"와 "HW가 바라는 대기 방식"이 서로 맞지 않는다**는 사례다.

### 2.6 한계 종합 (우리 상황 기준)

| | SW 수정 없이 동작 | 카운터 spin 처리 | µs 단위 barrier | 실제 전력·에너지 평가 | 우리 환경 적용 |
|---|---|---|---|---|---|
| Thrifty | ✗ (라이브러리 수정) | 해당 없음 (SW가 직접 sleep 호출) | ✗ (Ocean 사례) | ✓ (Wattch) | 바이너리 재빌드 필요 |
| Spin detection (TPDS'06) | ✓ | **✗ (저자가 명시)** | ✓ (반복 3번째에 전환) | ✗ (시간 비율만) | 구현 가능 |
| PLE / Pause filter | ✓ | PAUSE가 있을 때만 | ✓ | — | PAUSE 없어 불가 |
| MWAIT / UMWAIT / Zawrs | ✗ (명시적 사용) | — | ✓ | — | 바이너리 수정 필요 |
| HW barrier (filter, A64FX, MiSAR) | ✗ | — | ✓ (빠름) | 일부 | ISA·바이너리 수정 필요 |
| DVFS / criticality | 대체로 ✓ | — | ✗ (전환 지연) | ✓ | McPAT 다중 주파수 모델 필요 |

**빈칸이 겹치는 곳**: **SW를 고치지 않고 + 카운터 spin을 포함한 2단계 대기를 + µs 단위에서 + 실제 전력으로 평가한** HW 기법이 없다.

---

## 3. Specialization 아이디어

공통 구성: 세 변형은 하나의 `gem5.opt`에서 옵션으로 고른다.
- Baseline: 지금 gem5 그대로.
- 원래 기법: Li 외(TPDS'06) 방식의 엄격한 spin 감지 + 얕은 저전력 모드 + 무효화로 깨우기. 카운터 spin은 감지하지 못하고 trylock 루프만 잡을 것으로 예상한다 [추론].
- 개선안: 아래 아이디어 중 하나 또는 조합.

기본 구성 요소(I1~I4가 공유)는 **커밋 단계의 spin 감지기**다. 엄격한 버전(원래 기법)과 카운터를 허용하는 버전(개선안)을 둘 다 만든다.

### I1. 카운터 허용 spin 감지 + fetch 조절 (HW가 PAUSE를 대신 넣는 방식)

- **내용**
  - Spin Condition 1을 완화한다. 반복마다 **일정한 값만큼 바뀌는 레지스터나 스택 store(induction variable, 반복 변수)**는 "의미 없는 상태 변화"로 허용한다.
  - 감지되면 fetch를 주기적으로 멈춰(예: 반복마다 수십~140사이클) 추측 실행과 명령 수를 줄인다. Skylake PAUSE와 같은 효과다.
- **기대 효과**: 커밋 명령과 활동량이 줄어 dynamic 전력이 줄어든다. 코어는 깨어 있으므로 깨어나는 지연이 없다. 플래그가 바뀐 뒤 반응이 최대 한 번의 멈춤만큼 늦어진다.
- **HW 비용**: SDT와 RUB에 induction 판정 필드(값 차이 저장, 비교기)를 추가하고, fetch에 카운터를 단다.
- **단점**: 클록과 leakage는 그대로라 전력 절감이 I2보다 작다.

### I2. 카운터 허용 spin 감지 + 자동 MONITOR/MWAIT (핵심 아이디어)

- **내용**
  1. I1의 감지기로 spin이 확정되면(예: 3~4번 반복), 루프 안에서 읽은 공유 주소(최대 1~2줄)를 감시 대상으로 자동 등록한다.
  2. 그 지점에서 젊은 명령을 버리고 스레드를 멈춘다(gem5의 MWAIT 경로를 재사용).
  3. 감시하던 줄이 무효화되면 깨어나 루프를 다시 실행한다. 플래그가 바뀌었으니 바로 빠져나간다.
  4. **타임아웃**: SW가 의도한 spin 한도(남은 반복 × 반복당 사이클)가 지나면 깨운다. 그러면 SW가 원래 하던 대로 block으로 넘어간다. 프로그램에서 보이는 차이는 "spin이 몇 번 돌았는가"라는 타이밍뿐이라, 정확성에는 영향이 없다 [추론, 보고서에서 논증 필요].
  5. trylock 반복 루프에도 같은 방식을 쓴다. lock 줄을 감시하다가 해제(무효화)되면 깨운다. 그러면 실패하는 RMW가 줄어 ping-pong도 줄고, 해제하는 스레드가 빨라질 수 있다.
- **기대 효과**
  - 전력: 대기 중 dynamic 전력이 사라진다(quiesce → McPAT idle). streamcluster 8코어는 커밋 명령의 59%가 대기였으므로 큰 폭의 전력·에너지 감소가 예상된다.
  - 온도: 평균 전력이 줄어 최고 온도도 내려간다.
  - 성능: 깨어나는 지연(멈춘 코어를 다시 돌리고 파이프라인을 채우는 시간)만큼 느려질 수 있다. 반대로 trylock ping-pong이 줄면 빨라질 수도 있다.
- **HW 비용**: 감지기 + 감시 레지스터 1~2개(MONITOR와 같은 수준) + 타이머 1개.
- **선행연구와의 차별점**
  - Li 외: 카운터 spin을 처리하고, 실제 전력으로 평가하고, 루프 주소만 감시한다(저자들이 제안만 하고 구현하지 않은 정밀 버전).
  - Thrifty: SW 수정이 필요 없고, 예측 없이 무효화로 깨어나므로 µs 단위 barrier에서도 동작한다.
  - MWAIT/Zawrs: SW가 명시적으로 쓰지 않아도 된다.

### I3. I2 + PC 기반 대기 시간 예측으로 저전력 깊이 선택

- **내용**: Thrifty의 BIT 예측을 HW만으로 한다. barrier의 BCT PC를 키로 하는 작은 표에 지난 대기 시간을 저장하고, 예측값으로 상태를 고른다.
  - 예측 대기 > break-even: power gating(leakage까지 절감).
  - 그보다 짧으면 clock gating만.
  - 예측 시간 조금 전에 미리 깨우는 내부 깨우기를 더해 hybrid로 만든다.
- **기대 효과**: 긴 대기에서 leakage까지 줄인다. 미리 깨워 성능 손실을 줄인다.
- **우리 데이터에서의 문제**: streamcluster의 대기는 µs 단위라 power gating의 break-even을 넘기 어렵다. 긴 대기는 canneal과 freqmine에 있지만, 그곳의 스레드는 이미 커널에서 잠들어 있다(quiesce) [추론]. **측정해 보기 전에는 이득이 불확실하다.**
- **추가 문제**: McPAT에서 power gating을 모델링해야 한다(leakage를 줄이는 방식). 지원 여부와 방법을 확인해야 한다.

### I4. spin 중 RMW 억제 (I2에 포함 가능)

- **내용**: spin으로 감지된 루프 안에서 실패하는 원자적 RMW(trylock의 `lock cmpxchg`)를 반복하면, 실행하지 않고 그 줄의 무효화를 기다린다. 사실상 TTAS를 HW가 자동으로 하는 셈이다.
- **기대 효과**: coherence ping-pong 감소로 lock을 쥔 스레드와 해제하는 스레드가 빨라진다. 성능 쪽 근거가 된다.
- **확인 필요**: 우리 gem5에서 trylock 반복이 실제로 얼마나 트래픽과 지연을 만드는지.

### I5. 잠든 코어의 전력 예산을 임계 스레드에 몰아주기

- **내용**: N−1개 코어가 barrier에서 자는 동안, 아직 계산 중인 마지막 스레드의 코어를 더 높은 주파수로 올린다. Turbo처럼 전체 전력 예산 안에서 옮기는 방식이다.
- **기대 효과**: barrier 구간 시간이 줄어 성능이 오른다. 전력은 예산 안에서 유지된다.
- **문제**
  - gem5에서 코어별 클록 도메인과 DVFS 핸들러를 써야 한다.
  - McPAT와 HotSpot 파이프라인이 단일 주파수와 정상 상태(steady state)를 가정하고 있어, 구간별 전력 모델이 필요하다.
  - µs 단위 barrier에서는 DVFS 전환 지연이 너무 크다.

### I6. HW barrier 유닛 (barrier filter 방식)

- **내용**: 전용 명령이나 메모리 맵 장치로 barrier를 HW가 처리한다. 도착을 HW가 세고, 마지막 도착 때 한 번에 모두 깨운다.
- **기대 효과**: barrier 지연 자체가 줄어 성능이 오른다(streamcluster 8코어가 4코어보다 느린 문제의 직접 해결).
- **문제**: streamcluster의 barrier 라이브러리를 바꿔 다시 빌드하고 디스크 이미지에 넣어야 한다. **"바꾸는 건 기법 하나뿐, 같은 워크로드" 규칙에 비춰 논란이 될 수 있다.** x86 gem5에 새 명령을 추가하려면 디코더와 마이크로코드를 고쳐야 한다.

---

## 4. 난이도 정리

- 구현 난이도: gem5 시뮬레이션 안에서 구현하는 난이도
- 설명 난이도: 보고서에서 "한계 → 제안 → 결과의 이유"를 설득력 있게 쓰는 난이도

| 아이디어 | 구현 난이도 | 구현 내용과 위험 | 설명 난이도 | 설명할 점과 위험 |
|---|---|---|---|---|
| 공통: 엄격한 spin 감지 (원래 기법) | **중** | O3 commit 단계(`cpu/o3/commit.cc`)에 SDT·RUB 추가. silent store 판정은 시뮬레이터에서 functional read로 이전 값을 비교(HW에서는 ECC 검증으로 가정) | 하 | 원 논문 구조를 그대로 따름 |
| 공통: 카운터 허용 감지 (개선) | 중 (+하) | RUB에 값 차이 필드를 두고 반복마다 같은 차이인지 비교. 스택 store도 같은 방식 | 중 | "왜 카운터를 무시해도 안전한가"(타이밍만 다름)를 논증해야 함 |
| **I1** fetch 조절 | **하~중** | 감지 결과를 fetch에 전달해 N사이클 멈춤. 정확성 위험이 거의 없음 | **하** | PAUSE와 같은 원리라 설명이 쉬움. 다만 전력 절감 폭이 작아 "얼마나 의미 있나"를 숫자로 보여야 함 |
| **I2** 자동 MWAIT | **중상** | gem5 MWAIT 경로(`armMonitor`, `doMonitor`, `wakeup`) 재사용. commit에서 squash + suspend, 깨어난 뒤 루프 재실행, 타임아웃 이벤트, 무효화가 suspend 전에 도착하는 경쟁 처리(`gotWakeup` 또는 `recv_invalidate`), 인터럽트로 깨우기 확인. 예상 수백 줄 C++. 전력은 `quiesceCycles` → McPAT idle로 바로 반영됨 | **중** | MWAIT 비유로 직관적임. 정확성(타임아웃, 가짜 깨우기), 깨어나는 지연과 전력 tradeoff를 숫자로 보여야 함. 선행연구 한계 두 개(카운터 미감지, SW 수정 필요)에 정확히 대응해 이야기가 깔끔함 |
| **I3** 대기 예측 + 깊이 선택 | **상** | I2 + PC 예측 표 + 다단계 상태 + 미리 깨우기. McPAT에서 power gating(leakage 감소)을 모델링해야 함. 우리 대기가 짧아 이득이 안 나올 위험 | **상** | break-even, 예측 정확도, 상태별 지연·전력 가정을 모두 근거와 함께 써야 함. 가정이 많아 지적받기 쉬움 |
| **I4** RMW 억제 | 중 (I2에 붙이면 +하) | trylock의 `lock cmpxchg` 실패를 감지해 실행 대신 감시. x86 locked 마이크로옵 처리 확인 필요 | 중 | TTAS를 HW가 자동으로 한다고 설명할 수 있음. 성능 이득이 측정돼야 의미가 있음 |
| **I5** 전력 예산 이동 | **상** | 코어별 클록 도메인과 DVFS + glue, McPAT, HotSpot을 구간별·주파수별 전력으로 확장 | 상 | 전력 예산 가정, DVFS 전환 지연이 µs barrier에 맞지 않는 문제를 설명해야 함 |
| **I6** HW barrier | **상** | x86 새 명령 또는 MMIO 장치 + PARSEC 바이너리 재빌드와 디스크 이미지 수정 | 중 | 원리는 쉬움. "같은 워크로드" 규칙 위반 논란을 해명해야 함 |

### 실험 예산 (팀원 PC 기준 실행 시간)

- 1회 실행: streamcluster 4코어 약 91분, 8코어 약 200분. freqmine 8코어 약 192분, canneal 8코어 약 43분, blackscholes 약 10분.
- 멀티코어는 편차가 커서 변형마다 3회 이상 반복이 필요하다(streamcluster 8코어 sd 11.5 ms, 약 14%).
- 8코어로 4개 벤치마크 × 3변형 × 3회 하면 실행 시간 합이 약 67시간이다. 동시 2개면 약 33시간.
- 4코어로 하면 약 46시간, 동시 2개면 약 23시간.
- 개발 중에는 `--roi-max-ms`로 ROI를 몇 ms만 돌려 빠르게 반복한다.
- 8코어 gem5의 메모리 사용량을 확인해 동시 실행 수를 정해야 한다.

---

## 5. 추천과 다음 단계

**추천: I2(자동 MWAIT)를 중심으로, I4를 붙이고, I1은 비교용 또는 대안으로 둔다.**
- 선행연구 한계 두 가지(Li 외의 카운터 미감지, Thrifty와 MWAIT의 SW 수정 필요)에 정확히 대응한다.
- gem5에 MWAIT 깨우기 경로가 이미 있어 구현 위험이 줄어든다.
- 전력 효과가 기존 glue 경로(`quiesceCycles` → McPAT idle)로 바로 반영된다.
- 세 변형이 "감지 규칙과 대기 방식"만 다르고 나머지가 같아서 과제 규칙에 맞는다.

**다음 단계**
1. streamcluster 4코어를 `--roi-max-ms`로 짧게 돌려, 늘어난 명령이 `parsec_barrier_wait`의 두 루프(`b728`~`b746`, `b750`~`b75b`)에서 나오는지 PC 단위로 확인한다(Exec debug flag).
2. 엄격한 감지기(원래 기법)부터 구현해 그 짧은 구간에서 감지 결과를 확인한다. 카운터 루프는 놓치고 trylock 루프는 잡는지 본다.
3. 카운터 허용 감지와 자동 MWAIT를 구현한다.
4. McPAT 쪽: idle 사이클의 leakage 처리 방식과, 감지기·감시 HW 비용(작은 CAM과 레지스터)을 어느 component로 근사할지 정한다.

---

## 출처

**원문을 읽은 논문**
- Li, Martínez, Huang, "The Thrifty Barrier", HPCA 2004: https://sites.rochester.edu/michaelhuang/wp-content/uploads/2023/03/hpca04.pdf
- Li, Lebeck, Sorin, "Spin Detection Hardware for Improved Management of Multithreaded Systems", IEEE TPDS 2006: https://people.ee.duke.edu/~sorin/papers/tpds06_spinning.pdf

**초록, 자료, 후속 서술로 확인한 것**
- Sampson et al., Barrier filter, MICRO 2006: https://cseweb.ucsd.edu/~calder/abstracts/MICRO-06-Barriers.html
- Barrier filter 특허: https://patents.google.com/patent/US7587555
- A64FX HW barrier (FAU): https://hpc.fau.de/2021/12/02/kernel-module-for-the-a64fx-hardware-barrier/
- A64FX ECM 모델링 논문: https://arxiv.org/pdf/2103.03013
- libomp A64FX RFC: https://lists.llvm.org/pipermail/openmp-commits/2022-March/017697.html
- Gupta, Fuzzy barrier, ASPLOS 1989: https://www.cs.ucr.edu/~gupta/research/Publications/Comp/p54-gupta.pdf
- Liang & Prvulovic, MiSAR, ISCA 2015: https://faculty.cc.gatech.edu/~milos/Papers/2015_ISCA_MiSAR.pdf
- SynCron (SSB/LCU/MiSAR 비교): https://arxiv.org/pdf/2101.07557
- Ros & Kaxiras, Callback, ISCA 2015: https://webs.um.es/aros/papers/pdfs/aros-isca15.pdf
- Cai et al., Meeting points, PACT 2008: https://dblp.org/rec/conf/IEEEpact/CaiGRMCG08
- Bhattacharjee & Martonosi, Thread criticality predictors, ISCA 2009: https://mrmgroup.cs.princeton.edu/papers/abhattac-isca2009.pdf
- Suleman et al., ACS, ASPLOS 2009: https://utw10235.utweb.utexas.edu/pub/suleman_asplos09.pdf
- Joao et al., BIS, ASPLOS 2012: https://www.pdl.cmu.edu/ftp/associated/bottleneck-id_Mutlu_asplos12.pdf
- Joao et al., UBA, ISCA 2013: https://utw10235.utweb.utexas.edu/people/joao/pub/joao_isca13.pdf
- Du Bois et al., Criticality stacks, ISCA 2013: https://soft.vub.ac.be/~jsartor/researchDocs/thread_critical.pdf
- Rajwar & Goodman, SLE, MICRO 2001: https://www.cs.auckland.ac.nz/courses/compsci703s1c/resources/SLE.pdf
- Intel TSX 가이드: https://www.intel.com/content/dam/develop/external/us/en/documents/making-the-most-of-intel-transactional-synchronization-extensions-roman-dementiev-10-may-2016-393551.pdf
- Karlin et al., Competitive spinning, SOSP 1991: https://www.cs.princeton.edu/research/techreps/TR-319-91
- Kim et al., C-Lock, IEEE TC 2014: https://dtl.yonsei.ac.kr/docs/International_Journal/[2014][IEEE_TC]C-Lock_Energy_Efficient_Synchronization_for%20Embedded_Multicore_Systems.pdf
- Spin 코어 주파수 스케일링 학위논문 (Wisconsin): https://minds.wisc.edu/items/5901cf95-bfb4-4157-b6a9-8f935e9a1713
- PAUSE와 Skylake 지연: https://www.intel.cn/content/www/cn/zh/developer/articles/technical/a-common-construct-to-avoid-the-contention-of-threads-architecture-agnostic-spin-wait-loops.html
- PLE / Pause filter (APLE 논문): https://cs.hofstra.edu/~jshan/papers/aple.pdf
- AMD Pause filter 커널 패치: https://lore.kernel.org/r/200909181451.09942.mark.langsdorf@amd.com
- Intel C0.1/C0.2 커널 패치: https://lore.kernel.org/all/20230310122110.895093-1-dedekind1@gmail.com/T/
- RISC-V Zawrs: https://docs.riscv.org/reference/isa/unpriv/zawrs.html
- Zawrs Linux spinlock 패치: https://lists.infradead.org/pipermail/linux-riscv/2023-May/032632.html
- Barrier 비용 측정 (2009): https://arxiv.org/pdf/0910.4865
- GNU OpenMP 세밀한 작업 오버헤드 (2025): https://arxiv.org/abs/2502.05293
- Wells, Chakraborty, Sohi, VM spin 관리 (PACT'06 슬라이드): https://ftp1.cs.wisc.edu/sohi/talks/Misc/BCN09/pwells_pact06.pdf

---

## 6. I1 확인 작업 (2026-11-28)

### 6.1 gem5 측정: 낭비된 명령은 어디서 나오는가

방법: streamcluster 8코어, 4-wide. gem5 Exec 트레이스(`ExecEnable,ExecMacro,ExecUser,ExecKernel`)를 PC별로 집계했다. 트레이스는 파이프로 바로 세서 디스크에 쓰지 않았다. 집계 스크립트: `out/p2probe_sc_c8/agg.awk`(gem5 출력 → PC별 개수), 범주 분류 스크립트는 바이너리 심볼을 쓴다. 출력은 `out/p2probe_sc_c8*/` (git에 올리지 않음).

**구간 A: ROI 시작 후 0~2ms (`pspeedy` 단계)**, 커밋 명령 5,176만 개

| 범주 | 명령 수 | 비율 |
|---|---|---|
| barrier: 카운터 spin 루프 (`parsec_barrier_wait`의 `b728`~`b746`, `b7c0`~`b7e0`) | 41.13M | **79.5%** |
| 실제 계산 (`pspeedy` 12.3%, `pkmedian` 1.7%) | 7.31M | 14.1% |
| 커널 (페이지를 0으로 채우는 루프 등) | 2.23M | 4.3% |
| 공유 라이브러리 (`lrand48` 등) | 1.05M | 2.0% |
| barrier: trylock 루프 | 0.04M | 0.1% |
| barrier: 나머지 | 0.01M | 0.0% |

- 카운터 spin 루프는 두 벌이다. barrier 방향(sense)이 단계마다 바뀌어서, 플래그가 1이 되기를 기다리는 루프와 0이 되기를 기다리는 루프가 따로 있다. 둘 다 스택에 카운터를 저장하고 PAUSE가 없다.
- **엄격한 감지기(Li 외)가 잡을 수 있는 trylock 루프는 0.1%뿐이다.** 원래 기법과 개선안의 차이가 클 것으로 예상된다.

**구간 B: ROI 시작 후 30~32ms** (pgain 단계, 153.33M 명령, PIE base 0x560d07880000)

| 분류 | 비율 |
|---|---|
| barrier 카운터 spin 루프 (b728 + b7c0) | **95.1%** (145.79M) |
| 유용한 일 (pgain 2.8%) | 2.9% |
| 커널 | 1.5% |
| 공유 라이브러리 | 0.5% |
| trylock 루프 | 0.0% (0.08M) |

- 코어 1, 3은 이 2ms 동안 거의 멈춤(7.7k 명령, quiesce). 나머지 6코어가 각 25M 안팎 명령을 commit.
- 두 spin 루프의 8개 PC가 각각 약 8.2M / 8.0M회씩 실행되어 상위를 모두 차지.
- 결론: 낭비된 명령은 사실상 전부 parsec_barrier_wait의 카운터 spin 루프에서 나온다. trylock/블록 경로는 무시할 수준.
- 출력: out/p2probe_sc_c8_mid/{summary.txt,pc_counts.tsv}. 시뮬 wallclock 4183 s.

### 6.2 선행연구는 정말 이것을 시도하지 않았는가

질문: "PAUSE가 없고, 반복마다 카운터가 바뀌는 spin 루프를 HW가 자동으로 감지해서 천천히 돌리는 것"을 시도한 연구가 있는가?

**감지 규칙을 원문(또는 특허 본문)으로 확인한 결과**

| 연구 | 감지 규칙 | 레지스터 카운터 | 메모리(스택) 카운터 (streamcluster) |
|---|---|---|---|
| Li, Lebeck, Sorin (TPDS'06) [원문] | 같은 BCT 사이 레지스터와 메모리 상태 불변 | ✗ (저자가 명시) | ✗ |
| Wells, Chakraborty, Sohi (PACT'06) [원문] | 1,024 커밋 안에 서로 다른 store 8개 미만 (사용자 코드는 load도) | ✓ (store가 없으면 통과) | ✗ (반복마다 새 값 store → 서로 다른 store 약 128개) |
| ElTantawy & Aamodt, DDOS (HPCA'18, GPU) [원문] | 탈출 조건 비교(setp)의 원천 값이 반복마다 같아야 spin | ✗ ("값이 바뀌면 일반 루프"가 설계 원리) | ✗ |
| Fujitsu US7165254 (2004) [특허 본문] | 같은 load가 연속으로 반복, store가 나오면 카운터 초기화 | ✓ | ✗ (store로 초기화) |
| Panasonic US8918664 (2010) [특허 본문] | 루프 반복 사이 의존성(loop-carried dependence)이 없으면 busy-wait | ✗ (카운터가 의존성) | ✗ |
| Intel US7587584 (2003) [특허 본문] | 알려진 lock 변수에 반복 접근 | lock 변수 기준이라 해당 없음 | 해당 없음 |
| US7337274 (SMT) [초록] | spinwait **명령**(PAUSE 같은 힌트)을 감지 | 힌트가 있어야 함 | 힌트가 있어야 함 |
| Intel PLE / AMD Pause filter [초록] | PAUSE 실행 빈도 | PAUSE가 있어야 함 | PAUSE가 있어야 함 |

**감지 후 조치(천천히 돌리기)는 이미 있다**
- x86 PAUSE(Skylake부터 최대 140사이클): SW가 넣어야 함.
- BOWS (HPCA'18, GPU): DDOS로 감지한 warp를 적응형 back-off 지연으로 늦춤. 성능 향상과 함께 dynamic 에너지를 크게 줄였다고 보고함.
- SMT 특허(US7337274): spin 스레드의 실행 자원 배분을 줄임.

**결론**
- "감지 후 천천히 돌리기"라는 **조치 자체는 새롭지 않다**(PAUSE, BOWS).
- **새로운 부분은 감지 규칙이다.** 조사한 모든 감지 규칙이 "반복마다 바뀌는 카운터"를 일하는 루프의 증거로 본다(DDOS는 그것을 설계 원리로 삼음). 그래서 **카운터가 있는 2단계 대기(spin-then-block)를 놓친다.** 특히 메모리(volatile) 카운터는 모든 규칙이 놓친다.
- 우리 측정에서 바로 그 루프가 커밋 명령의 79.5%다.
- 남는 위험: 비공개 산업 설계나 찾지 못한 논문이 있을 수 있다. 특허 검색은 Google Patents 키워드 검색 수준이었다.
- **⚠ 2026-11-30 정정:** 위 결론("조사한 모든 감지 규칙이 카운터 루프를 놓친다")은 틀렸다. NXP US10963036(2018), Huang et al. HPDC'21(BWD), Intel 특허 2건은 카운터 루프도 잡는다. §6.4 참고.

### 6.3 I1을 한다면 꼭 읽을 선행연구 5편

| # | 논문 | 왜 읽나 | 집중해서 볼 곳 |
|---|---|---|---|
| 1 | Li, Lebeck, Sorin, "Spin Detection Hardware for Improved Management of Multithreaded Systems", IEEE TPDS 2006 | **비교 대상(original 기법) 후보.** HW spin 감지의 기준 논문 | 감지 규칙(레지스터·store가 안 바뀌면 spin), 표 크기(SDT 16, RUB 64), 카운터 루프를 못 잡는다고 스스로 밝힌 부분 |
| 2 | Wells, Chakraborty, Sohi, "Hardware Support for Spin Management in Overcommitted Virtual Machines", PACT 2006 | 더 단순한 감지기(1024 commit 동안 고유 store 8개 미만). 구현이 쉬워 original 기법으로 쓰기 좋음 | 감지 창 크기와 임계값 선택 근거, 오감지율 |
| 3 | ElTantawy, Aamodt, "Warp Scheduling for Fine-Grained Synchronization", HPCA 2018 (DDOS + BOWS) | GPU에서 같은 문제(감지 + 늦추기). "감지 → back-off" 구조가 I1과 같음 | DDOS의 "값이 바뀌면 일반 루프" 규칙(I1이 고치는 지점), BOWS의 back-off 지연 조절 |
| 4 | Li, Martínez, Huang, "The Thrifty Barrier: Energy-Aware Synchronization in Shared-Memory Multiprocessors", HPCA 2004 | barrier 대기 중 에너지 절약의 대표 연구. 비교·관련연구 단락에 필요 | 대기 시간 예측 방식, 짧고 잦은 barrier(Ocean)에서 실패하는 이유, 라이브러리 수정 필요성 |
| 5 | Karlin, Li, Manasse, Owicki, "Empirical Studies of Competitive Spinning for a Shared-Memory Multiprocessor", SOSP 1991 | spin-then-block의 이론적 배경. parsec_barrier의 "35000번 돌고 잠들기"가 바로 이것 | 왜 일정 횟수만 spin하는지(경쟁 분석), spin 한도와 낭비의 관계 |

보조: Lepak & Lipasti silent store(ASPLOS 2000, store가 값을 안 바꾸는 경우), Intel 최적화 매뉴얼의 PAUSE 지연(Skylake ~140 cycle).

### 6.4 추가 조사 (2026-11-30): 카운터 루프를 잡는 기존 연구가 있는가

결론: **있다.** 카운터 루프를 잡는 방식은 두 갈래다.
- (A) **카운터 허용:** 일정하게 변하는 store를 허용한다. NXP 특허가 이 방식이고 우리 규칙과 원리가 같다.
- (B) **store를 아예 보지 않음:** 분기 패턴이나 캐시 미스만으로 판정한다. 그래서 카운터 루프도 결과적으로 잡힌다.

| 연구 | 종류 | 감지 규칙 | 메모리 카운터 루프 | 동작 | 확인 수준 |
|---|---|---|---|---|---|
| **NXP US10963036B2** (Mathur, Jain; 출원 2018-04-16, 등록 2021-03-30, Active) | HW (SoC CPU) | 뒤로 가는 분기를 만나면 루프 본문의 명령을 하나씩 검사한다. store는 "constant address and a constant-time data expression"이면 허용한다(청구항 11). constant-time expression = N번 반복 후 값을 식 하나로 계산할 수 있는 것. 갱신식은 UPD_OP = A + mem[B] + (C + mem[D])·Niter | **잡음 (A)**. `i++`는 C=1인 선형식. `i<MAX` 탈출은 Niter를 풀어 timer monitor로 처리 | CPU를 끄고, 쓰기 감시와 timer로 깨운다. 깨울 때 건너뛴 반복 수(경과 시간으로 추정)만큼 레지스터와 메모리를 다시 계산한다 | 공식 PDF 청구항과 본문을 직접 확인 |
| **Huang, Rao et al., HPDC'21** "Towards Exploiting CPU Elasticity via Efficient Thread Oversubscription", BWD | OS (LBR+PMC 사용) | 100 µs 동안 LBR 16칸이 모두 같은 backward 분기이고, TLB와 L1D 미스가 0이면 spin | **잡음 (B)**. store를 보지 않는다. 우리 루프는 스택 접근이 L1에 적중함 | 스레드를 내린다(oversubscription 상황). PARSEC(streamcluster 포함)으로 평가 | PDF 본문 직접 확인 |
| **Intel US11847008B2** (출원 2018, 등록 2023) | HW/PCU | PMU의 branch miss/hit 비율(또는 cache 비율)이 기준 이하이면 poll loop | 잡음 (B)로 추정. store를 언급하지 않음 | DVFS. NIC 패킷 polling이 대상 | 본문(일부 요약) |
| **Intel US12282377B2** (출원 2021, 등록 2025) | HW | branch miss-to-hit 비율 < 임계(예: 0.01%) + stall/pause/UMWAIT | 잡음 (B)로 추정. store를 언급하지 않음 | DVFS. 같은 poll-mode 대상 | 본문(일부 요약) |
| Intel Simics hypersim | 시뮬레이터 가속 | 자동 감지는 "store가 없는 루프"만. 수동 패턴은 카운터 루프도 지원(건너뛴 반복 수로 레지스터 갱신) | 자동: 못 잡음 / 수동: 잡음 | 시뮬레이션에서 시간 건너뛰기 | 문서 직접 확인 |
| Oracle US9304776 / US10191741 (Dice, Moir; 2012) | HW | 주로 PAUSE 빈도. 보조 조건으로 "다른 스레드에 보이지 않는 결과" 등 | 불명확 (PAUSE 없으면 경로 없음) | 분기 예측을 탈출 쪽으로 | 본문 확인 |
| Panasonic US20110219257 (2008) | HW | 같은 주소에서 같은 데이터를 반복 load | 메모리 카운터는 못 잡음 (load 값이 바뀜) | 클럭/전압 낮춤 | 본문 확인 |
| Intel US8230203 (2007) | HW (VM) | PAUSE 시간 간격과 IP | 못 잡음 (PAUSE 필요) | VM exit | 본문 확인 |
| Renesas US20110179226 (2010) | HW | SW가 LDS/SPIN 명령을 써야 함 | 해당 없음 | 캐시가 응답을 멈춤 | 본문 확인 |
| Panasonic US8214662 (2007) | HW | barrier 변수의 원자적 감소를 봄 (spin 감지 아님) | 해당 없음 | DVFS 또는 sleep | 본문 확인 |
| Singh MS thesis (UW, 2013, Nam Sung Kim) | SW API | 동기화 라이브러리에 API를 넣음 | 해당 없음 | spin 중 F/2N | PDF 직접 확인 |
| SpinWise (Asgharimoghaddam, Kim, CAN 2016) | ? | 원문 접근 실패 | 미확인 | ? | 서지만 |
| "Automated dynamic detection of busy-wait synchronizations" (SPE), "Busy Wait Analysis" | SW 분석 | 원문 접근 실패 | 미확인 | – | 서지만 |

**우리 아이디어의 위치 (정정된 판단)**
- "카운터 허용 감지"라는 **원리는 새롭지 않다.** NXP 특허(2018)가 같은 원리(일정하게 변하는 store 허용)를 이미 청구했다. 우리 I2(감지 + 저전력 대기 + 쓰기 감시 + timer)도 NXP 특허의 동작과 겹친다.
- store를 보지 않는 감지기(BWD, Intel poll loop)도 카운터 루프를 잡는다.
- 아직 남는 차이(근거가 될 수 있는 것):
  1. Wells식 창/CAM 감지기에 규칙 하나만 추가한 **저비용 변형**. NXP는 루프 명령을 하나씩 분석하는 별도 컨트롤러다.
  2. OoO 멀티코어 + PARSEC spin-then-block barrier에서 **정량 평가**: 재현율 0% → 99%, 시간·에너지·온도, 대기 길이별 손익, SW 한도 확대와 비교. 위 특허들에는 평가가 없고, BWD는 oversubscription 상황의 OS 정책이다.
  3. 동작으로 "늦추기"를 쓴 점, 그리고 spin-then-block 창이 늘어나는 효과(잠들기 회피)의 분석.
- 보고서에서는 NXP 특허와 BWD를 **반드시 인용**해야 한다. "아무도 하지 않았다"는 주장은 쓰면 안 된다.
- 추가로 하면 좋은 비교: store를 아예 보지 않는 규칙(load만 보는 Wells 변형, 또는 BWD식)과의 오감지 비교. "왜 store를 버리지 않고 카운터만 허용하나"에 대한 답이 된다.
- 조사 한계: SpinWise, SPE 2009 논문은 원문을 읽지 못했다. Google Scholar의 인용 목록(Li TPDS'06: IEEE 기준 논문 34편, 특허 10건)을 전부 확인하지는 못했다.

**출처**
- NXP: https://patents.google.com/patent/US10963036B2/en (공식 PDF https://patentimages.storage.googleapis.com/46/4b/ad/d8047e8c112f93/US10963036.pdf)
- BWD: https://ranger.uta.edu/~jrao/papers/HPDC21-1.pdf
- Intel: https://patents.google.com/patent/US11847008B2/en , https://patents.google.com/patent/US12282377B2/en , https://patents.google.com/patent/US8230203B2/en
- Simics: https://intel.github.io/simics/docs/model-builder-user-guide/writing-hypersim-patterns.html
- Oracle: https://patents.google.com/patent/US9304776B2/en
- Panasonic: https://patents.google.com/patent/US20110219257A1/en , https://patents.google.com/patent/US8214662B2/en
- Renesas: https://patents.google.com/patent/US20110179226A1/en
- Singh thesis: https://minds.wisc.edu/items/5901cf95-bfb4-4157-b6a9-8f935e9a1713
- DDOS/BOWS: https://people.ece.ubc.ca/aamodt/publications/papers/eltantawy.hpca2018.pdf
