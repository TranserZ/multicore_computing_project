# I1 타당성 검토: 카운터 허용 spin 감지 + fetch 늦추기

작성일 2026-11-29. 분석 메모입니다(보고서 문장 아님).

## 한 줄 결론

- **선행연구 기준:** 아이디어는 타당해요. 다만 새로운 부분은 "감지 규칙" 하나로 좁아요. "늦추기" 동작 자체는 PAUSE, BOWS 등에 이미 있어요.
- **실험 기준:** 개선 가능성이 커요. 정답을 아는(oracle) 감지기로 상한을 재 보니, streamcluster 8코어에서 실행 시간이 **약 1.6배 짧아지고 에너지가 약 39% 줄었어요**(기준선 9회 평균 86.6 ms, 3.31 J 대비. runs.csv 6회만 보면 1.47배, 35%).
- **이유는 예상과 달라요:** 전력(W)과 온도는 거의 그대로예요. 이득은 "spin이 아껴 쓰는 에너지"에서 나온 게 아니에요. **늦추기가 spin-then-block의 잠들기 시점을 늦춰서, 잠들었다 깨는 비용을 없앤 것**에서 나왔어요. 보고서의 주장과 비교 실험은 이 점에 맞춰 다시 짜야 해요.

---

## 1. 선행연구 기준 타당성

### 1.1 문제 자체는 진짜인가 → 예

| 근거 | 내용 |
|---|---|
| 우리 측정 (gem5 trace) | streamcluster 8코어에서 commit된 명령의 79.5%(ROI 0–2ms), 95.1%(30–32ms)가 barrier 카운터 spin 루프예요. |
| runs.csv | 8코어가 1코어보다 명령을 2.4배 더 실행해요(2783M vs 1145M). 그런데도 4코어보다 느려요(79.5 vs 63.7 ms). |
| Falsafi 외, ATC'16 | 실제 Intel 칩에서 busy-wait은 코어를 최고 속도로 돌려 전력을 많이 써요. 사용자 코드가 쓸 수 있는 해결책(PAUSE, DVFS, mwait)은 모두 부족하다고 결론내요. |

### 1.2 이미 누가 했는가 → 감지 규칙은 아니에요. 늦추기 동작은 이미 있어요

| 연구 | 무엇을 하나 | 우리 루프(메모리 카운터 + PAUSE 없음)를 잡나 |
|---|---|---|
| Li, Lebeck, Sorin (TPDS'06) | 레지스터·메모리 상태가 안 바뀌면 spin | ✗ (카운터 루프를 못 잡는다고 저자가 직접 밝힘) |
| Wells, Chakraborty, Sohi (PACT'06) | 1024 commit 동안 고유 store가 8개 미만이면 spin | ✗ (반복마다 새 값을 store) |
| DDOS (HPCA'18, GPU) | 탈출 조건의 입력값이 같으면 spin | ✗ (설계상 "값이 바뀌면 일반 루프") |
| Fujitsu/Panasonic/Intel 특허 | store 시 초기화, loop-carried 의존성, lock 변수 | ✗ |
| Intel PLE, AMD Pause filter, SMT 특허 | PAUSE(힌트 명령)를 셈 | ✗ (PAUSE 없음) |
| PAUSE, BOWS, SMT 특허 | **감지한 뒤 늦추기** | 동작 자체는 이미 있는 것 |

정리하면 이래요.
- **새로운 것:** "일정하게 증가하는 카운터(같은 주소, 일정한 증가량)는 무시하고 spin으로 판정하는 규칙"이에요.
- **새롭지 않은 것:** 늦추기 동작이에요.
- **범위가 좁은 점:** 레지스터에 있는 카운터는 Wells 방식이 이미 잡아요(store가 없으니까). 우리 개선이 꼭 필요한 경우는 **카운터가 메모리(volatile, 스택)에 있는 경우**예요. streamcluster의 `parsec_barrier`가 바로 이 경우예요.
- **남는 위험:** 공개되지 않은 산업 설계는 확인할 수 없어요. 보고서에는 "공개 문헌 기준"으로 범위를 정해 두는 게 안전해요.

### 1.3 반론이 될 만한 것

| 반론 | 내용 | 대응 |
|---|---|---|
| "SW에 PAUSE를 넣으면 되잖아" | 맞아요. 소스를 고칠 수 있으면 그게 제일 쉬워요. | HW 기법의 존재 이유는 기존 바이너리와 PAUSE를 빠뜨린 코드예요. 또 gem5는 PAUSE를 **NOP으로만** 처리해요(`one_byte_opcodes.isa:323`). 그래서 gem5 안에서 PAUSE 효과를 보려 해도 비슷한 모델이 필요해요. |
| "실제 칩에서는 늦춰도 전력이 안 줄어" | Falsafi ATC'16: PAUSE를 넣었더니 전력이 오히려 **최대 4% 늘었어요**. mfence를 넣으면 최대 7% 줄었어요. | 우리 결과도 W는 거의 그대로예요(§2). 그래서 주장을 **"전력(W) 감소"가 아니라 "실행 시간·에너지 감소"**로 잡아야 해요. |
| "DVFS나 mwait이 더 낫지 않나" | DVFS 전환 약 5300 cycle, mwait에서 깨어나기 최소 약 1600 cycle (Falsafi ATC'16) | streamcluster의 barrier 간격은 **약 6µs(약 18k cycle)**예요. 이 간격에서 전환 비용이 크다는 점이 fetch 늦추기의 근거가 돼요. |
| "Thrifty Barrier가 이미 했잖아" | 대기 시간을 예측해 잠들기 | 짧고 잦은 barrier에서 실패해요(논문의 Ocean 사례). 게다가 barrier 라이브러리를 고쳐야 해요. |
| "늦추면 spin 횟수 한도가 꼬여" | Skylake에서 PAUSE가 10 → 140 cycle로 길어지자 .NET 등 **횟수 기반 spin**이 너무 오래 돌아 문제가 됐어요(Microsoft KB4527212). | 우리 실험에서 바로 이 효과가 나타났어요(§2.3). 이 workload에서는 이득이었지만, 다른 workload에서는 손해일 수 있어요. |

---

## 2. 실제로 돌려 본 결과: 개선 가능성(상한)

### 2.1 실험 방법

- **목적:** "감지가 완벽하다면 늦추기로 얼마나 좋아지나"라는 상한을 재요. 실제 감지기를 만들기 전에 해 볼 가치가 있는지 확인하는 단계예요.
- **oracle 감지기:** spin 루프의 되돌아가는 분기 두 개를 페이지 오프셋(0x746, 0x7e0)으로 알아봐요(PIE 주소는 페이지 단위로 정렬돼요). 대상은 사용자 공간의 뒤로 가는 분기뿐이에요.
- **늦추기:** 그 분기를 fetch하면 **140 cycle 동안 fetch를 멈춰요.** Skylake의 PAUSE 지연과 같은 값이에요.
- **구현 위치:** gem5 O3 `fetch.cc` / `fetch.hh` / `BaseO3CPU.py`에 50줄을 추가했어요. 기본값은 꺼짐(0)이에요.
  - 패치: `problem2/changes/spin_detect.patch` (oracle 늦추기 부분, `--spin-oracle-throttle`)
  - 별도 worktree `tools/gem5_p2`에서 빌드했고, 팀이 쓰는 `tools/gem5` 바이너리는 그대로예요.
- **실행:** 당시 `run_probe.sh`로 돌렸어요. 지금은 `GEM5=p2 problem2/scripts/run_variant.sh <이름> streamcluster 8 --spin-oracle-throttle 140`과 같아요.
  - gem5 설정은 기존 설정을 복사해 `--spin-oracle-throttle` 옵션 하나만 추가했어요.
  - 이후 기존 파이프라인(`--skip-gem5 --no-record`)으로 McPAT와 HotSpot을 돌렸어요.
  - runs.csv에는 기록하지 않았어요.
- **설정:** streamcluster simsmall, 8코어, width 4, 나머지는 P1 기본값이에요.

**오감지 점검:** 1코어로 5ms를 돌렸을 때(기다릴 일이 없는 상황) oracle은 **0번** 발동했어요.

### 2.2 결과

| 구성 | ROI 시간 | 명령 수 | 전력 | 에너지 (= 전력 × 시간) | 최고 / 평균 온도 |
|---|---|---|---|---|---|
| 기준선, runs.csv 8c 6회 평균 (원본 gem5) | 79.5 ms (62.9–97.4) | 2783M | 39.0 W | 3.10 J | 55.2 / – °C |
| 기준선, 이번 실행 3회 (패치 빌드, 늦추기 꺼짐) | 127.4 / 86.4 / 87.9 ms (평균 100.6) | 4473M / 3071M / 3027M | 36.1 / 38.4 / 37.8 W | 4.60 / 3.31 / 3.32 J (평균 3.75) | 54.6–55.1 / 53.5–54.0 °C |
| 기준선 9회 합친 평균 | 86.6 ms | – | – | 약 3.3 J | – |
| **oracle 늦추기 140 cycle, 2회** | **54.6 / 53.8 ms** | 1337M / 1334M | 36.9 / 37.2 W | **2.01 / 2.00 J** | 54.6–54.7 / 53.7–53.8 °C |
| (참고) 4코어 기준선 3회 평균 | 63.7 ms | 1263M | 25.9 W | 1.65 J | 54.5 / 53.1 °C |

- **runs.csv 평균 대비:** 실행 시간이 **1.47배 짧고**, 에너지가 **35% 적어요.** 기준선 6회 중 가장 빨랐던 실행(62.9 ms)보다도 빨라요.
- **4코어와 비교:** 8코어가 처음으로 4코어보다 빨라졌어요(54 vs 64 ms). 에너지는 여전히 4코어가 적어요(1.65 J).
- **반복 간 편차:** 늦추기 2회는 서로 1.5% 차이로 매우 안정적이에요. 기준선은 63–127 ms로 들쭉날쭉해요.
- **전력과 온도:** 거의 변화가 없어요(±1 W, ±0.1 °C).

### 2.3 왜 빨라졌나: 잠들기를 피했기 때문이에요

8코어의 cycle 합계를 비교했어요(코어당 3 GHz × ROI 시간).

| | 기준선 (이번 실행) | oracle 늦추기 (2회 평균) |
|---|---|---|
| 잠든 cycle (quiesce, 스레드가 block되어 코어가 쉼) | **549M (전체의 18%)** | 50M (3.8%) |
| 코어별 잠든 비율 | 코어 3은 **65%**, 코어 1은 27%, 나머지 5–11% | 모든 코어 2–5%로 고름 |
| spin 루프 반복 수 | 약 4억 회 (명령 약 33억 개) | 약 225만 회 |
| fetch가 멈춘 cycle | – | 전체의 25% |

해석은 이래요(아래 각 단계는 숫자와 맞아떨어지는 설명이에요).

1. `parsec_barrier`는 **35000번 돌고 나면 잠들어요**(spin-then-block).
2. 늦추기가 없으면 한 반복이 수 cycle이라, 35000번이 **약 35µs**면 끝나요. 이보다 오래 기다리는 스레드는 잠들어요.
3. 잠든 스레드는 깨어나는 데(futex, IPI, 스케줄링) 시간이 걸려요. 그동안 **다음 barrier에 늦게 도착**하고, 나머지 7개 코어가 더 오래 기다리게 돼요. 그러면 또 누군가 35µs를 넘겨 잠들어요. 이렇게 **악순환**이 생겨요.
4. 이 악순환 때문에 기준선 실행 시간이 63–127 ms로 들쭉날쭉한 것으로 보여요. 예전 native 실행에서 본 이상 현상(6.8초, cond_wait 15.9만 번)도 같은 현상으로 설명돼요.
5. 늦추기를 넣으면 한 반복이 약 143 cycle이 되어, 35000번이 **약 1.7ms**로 늘어나요. barrier 간격(약 6µs)보다 훨씬 기니까 **거의 아무도 잠들지 않아요.**
6. 동시에 spin 명령 수는 수십분의 일로 줄어요. 그래서 이 workload에서는 "오래 기다려도 깨어 있기"를 적은 비용으로 할 수 있게 돼요.

**전력(W)이 안 줄어든 이유:** 기준선에서는 코어가 18% 시간 동안 잠들어 있어서 전력이 낮았어요. 늦추기에서는 잠자는 시간이 줄어든 대신, spin이 쓰던 파이프라인 활동이 줄었어요. 둘이 서로 상쇄됐어요. McPAT는 quiesce만 idle로 보기 때문에, fetch가 멈춘 cycle도 "깨어 있는 cycle"로 계산돼요.

### 2.4 이 결과의 한계 (보고서 전에 꼭 확인할 것)

1. **기준선 편차가 매우 커요.** 기준선 9회가 62.9–127.4 ms에 퍼져 있어요(추가 2회는 86.4, 87.9 ms).
   - 잠든 cycle 비율이 15–18%로 모든 기준선에서 높았어요. 늦추기 실행은 3.5–4.1%예요.
   - 9회 중 가장 빠른 기준선(62.9 ms)도 늦추기(약 54 ms)보다 느려요.
   - 늦추기 3번째 반복은 KVM 부팅 중에 멈춰서(ROI 시작 전이라 패치와 무관) 다시 돌리고 있어요.
   - 패치 빌드에서 늦추기를 끈 결과가 원본 gem5와 같은지는 `regression_test.sh`로 확인해야 해요.
2. **oracle이라 상한일 뿐이에요.**
   - 실제 감지기는 몇 번 반복을 지켜본 뒤에야 판정하고, 하드웨어 표가 필요하고, 오감지도 생길 수 있어요.
   - 카운터 허용 감지기는 아직 만들지 않았어요.
3. **이득의 대부분은 "spin-then-block 시점 변화"에서 나와요.**
   - 그래서 "SPIN_COUNTER_MAX를 크게 하면 되지 않나"라는 반론이 나올 거예요.
   - 그 경우 잠들기는 피하지만, spin 명령(=에너지)은 훨씬 많아져요.
   - 이 비교를 실험으로 보이면 주장이 단단해져요. 디스크 이미지 사본에서 `cmp $0x88b7`의 상수를 바꾸는 방법이 있어요.
4. **기다림이 긴 workload에서는 손해일 수 있어요.**
   - 원래 35µs 뒤 잠들던 스레드가 1.7ms 동안 깨어 있게 돼요. 사실상 잠들기가 사라지는 셈이에요.
   - 코어 수보다 스레드가 많은 환경에서는 특히 나빠요(.NET Skylake 문제와 같은 방향).
   - 개선안 후보: 늦춘 상태로 일정 시간이 지나면 원래 속도로 돌려 SW가 빨리 잠들게 하기, 또는 늦추기 대신 mwait처럼 잠들기(I2).
5. **benchmark 하나에서 본 결과예요.** 다른 3개(blackscholes, canneal, freqmine)에서는 오감지 점검과 "효과 없음"을 확인해야 해요. 이 셋은 barrier spin이 적어요.
6. **늦추는 길이(140 cycle) 하나만 봤어요.** 20, 500, 1000 cycle을 돌려 보면 깨어나는 지연과의 trade-off를 보여 줄 수 있어요.

---

## 3. Problem 2 구성에 대한 제안

| 변형 | 내용 | streamcluster에서 예상 |
|---|---|---|
| Baseline | 원본 gem5 | runs.csv |
| Original | Wells식 감지기 (고유 store 8개 미만 / 1024 commit) + 같은 늦추기 | **기준선과 같아야 함** (이 루프를 못 잡음). 구현해서 실제로 확인해야 해요. |
| Proposed | 카운터 허용 감지기 + 늦추기 | oracle 결과(약 54 ms)에 가까워야 함 |
| (참고) Oracle | 이번 실험 | 상한 |

다음 할 일을 순서대로 적으면 이래요.
1. 추가 반복 결과를 확인해요(진행 중).
2. `problem2-<기법>` 브랜치를 만들어요(사용자 확인 후).
3. Original과 Proposed 감지기를 구현해요.
4. 늦추기를 끈 상태에서 regression_test로 Baseline이 원본과 같은지 확인해요.
5. 4개 benchmark × 3개 변형을 실행해요.
6. 감지기 표(CAM 등)의 비용을 McPAT에 넣어요.

## 출처

- Falsafi, Guerraoui, Picorel, Trigonakis, "Unlocking Energy", USENIX ATC 2016: https://www.usenix.org/conference/atc16/technical-sessions/presentation/falsafi (§4: PAUSE는 전력을 최대 4% 늘리고, mfence는 최대 7% 줄이고, DVFS 전환은 5300 cycle, mwait 깨어나기는 1600 cycle)
- Li, Lebeck, Sorin, "Spin Detection Hardware…", TPDS 2006: https://people.ee.duke.edu/~sorin/papers/tpds06_spinning.pdf
- Wells, Chakraborty, Sohi, "Hardware Support for Spin Management in Overcommitted VMs", PACT 2006: https://ftp.cs.wisc.edu/sohi/papers/2006/pact2006-spin-vm.pdf
- ElTantawy & Aamodt, HPCA 2018 (DDOS/BOWS), 관련 특허 US11768715: https://patents.google.com/patent/WO2019165428A1/en
- Panasonic US8918664 (busy-wait 감지 후 전력 절감): https://image-ppubs.uspto.gov/dirsearch-public/print/downloadPdf/8918664
- Microsoft KB4527212 (Skylake PAUSE 140 cycle과 .NET spin-wait): https://support.microsoft.com/en-us/help/4527212/long-spin-wait-loops-in-net-framework-on-intel-skylake
- Intel, architecture-agnostic spin-wait loops (PAUSE 횟수를 고정하지 말고 시간 기준으로 하라는 권고): https://www.intel.cn/content/www/cn/zh/developer/articles/technical/a-common-construct-to-avoid-the-contention-of-threads-architecture-agnostic-spin-wait-loops.html
- Cai 외, Meeting Points (PACT'08) / Bhattacharjee & Martonosi, Thread Criticality Predictors (ISCA'09): https://mrmgroup.cs.princeton.edu/papers/abhattac-isca2009.pdf (barrier에서 빠른 스레드를 DVFS로 늦추는 연구. 전환이 느려 µs 단위 barrier에는 맞지 않음)
- 나머지 원문 분석: `problem2/notes/sync_survey.md` §2, §6
