# 오탐 실험과 특허(NXP) 비교 결과 (2026-12-13, 김태연)

분석 메모다. 보고서 문장이 아니다.

공통 설정:
- O3 4-wide, ROB 128, L2 2 MiB, 3 GHz (P1과 같다). 감지 창 1024 commit, 한도 8, 늦추기 140 cycle.
- 패치: `problem2/changes/spin_detect.patch`. 이번에 mode 3(특허 규칙)과 mode 4(polling 조건)를 추가했다.
- 실행 목록: `problem2/queues/*.txt`. 결과: `problem2/results/p2_fp_patent_runs.csv`, `fp_micro.csv`, `fp_parsec_pcs.csv`.

## 요약

| 질문 | 답 | 근거 |
|---|---|---|
| 특허 규칙은 barrier 카운터 spin을 잡는가 | **예, 99.99%** | streamcluster 8코어 2 ms 감지만: 정답 back-edge 4,286,124개 중 4,285,668개 (§1-2) |
| 그러면 우리 감지 규칙은 새롭지 않은가 | **감지 규칙만으로는 새롭다고 하기 어렵다** | 특허 청구항 11: "constant address and a constant-time data expression"인 store를 대기 루프로 인정 |
| 차이는 어디에 있나 | **동작(action)** | 특허는 코어를 끄고, 깨울 때 "끄지 않았다면 됐을 상태"로 맞춘다(청구항 1). 실행 시간이 그대로라 너무 빨리 잠드는 문제는 남는다. 우리는 spin을 늦춰서 잠드는 시점을 바꾼다 (§1-3) |
| 오탐: 진짜 계산을 spin으로 잡는가 | **잡는다. 늦추기를 켜면 그 루프가 4–35배 느려진다** | fpbench 계산 루프 7개 중 제안(mode 2)은 5개를 잡는다 (§2-1) |
| 오탐을 줄일 수 있나 | **일부. mode 4(polling 조건)가 2개를 뺀다** | mode 4는 레지스터 계산 루프와 volatile 카운터 루프를 빼고, barrier 재현율 99.5%를 유지한다 (§2-1, §2-2) |
| PARSEC 사용자 코드 오탐 | mode 2·4는 0건(4개 벤치마크). 특허 규칙은 libc 루프 1곳 | 나머지는 모두 커널. 진짜 대기와 오탐을 함수별로 나눴다 (§2-2) |

## 1. 특허 테스트: NXP US10963036B2

### 1-1. 특허 내용 (원문 PDF 기준)

- 제목 "Idle loop detection and control for processors". NXP, 2018-04-16 출원, 2021-03-30 등록.
- 감지 (본문 FIG. 8–9, 청구항 2, 10–13):
  - 뒤로 가는 non-call 분기를 만나면 그 루프(LS–LE)를 배운다.
  - store: 주소가 상수이고, 데이터가 "constant-time expression"이어야 한다. 즉 N번 반복 후의 값을 식 하나로 계산할 수 있어야 한다(i++ 등).
  - load: 주소가 상수여야 한다.
  - 계산 명령: constant-time expression이어야 한다.
  - 분기: 목적지가 루프 안이면(중첩 루프, if-then-else) 탈락. 함수 호출도 탈락.
- 동작 (청구항 1, 본문):
  - 대기 루프로 판정되면 코어를 disabled mode로 둔다.
  - 깨우는 조건: 감시 주소에 대한 버스 쓰기/읽기, 계산해 둔 반복 수 Niter가 끝나는 시각의 타이머, 인터럽트.
  - 깨울 때: "update the processor to a state the processor would attain if the processor were not disabled" (청구항 1). 건너뛴 반복만큼 카운터 값을 계산해 써 넣는다.
- 특허 본문은 시스템 시뮬레이터(가상 플랫폼)에서 시뮬레이션을 빠르게 하는 용도도 함께 설명한다. 청구항은 프로세서 하드웨어로 쓰여 있다.

### 1-2. 감지 규칙 비교: mode 3 = 특허 규칙

구현 (`spin_detector.hh`의 `LoopIdleDetector`, commit 단계):
- commit된 뒤로 가는 분기 LE → LS로 루프를 정한다.
- 첫 반복에서 명령 PC 순서와 메모리 접근(PC, 주소, 값)을 기록한다.
- 이후 반복마다 비교한다: PC 순서가 같고(안쪽 분기 없음), 주소가 같고, store 값이 매번 같은 증가량으로 변해야 한다. 루프 밖으로 나가면(호출, 탈출) 탈락한다.
- 3번 반복이 통과하면 대기 루프로 판정한다. 이후 반복이 하나라도 어긋나면 판정을 푼다.
- 차이: 특허는 레지스터 계산도 constant-time인지 본다. 우리 구현은 레지스터 값을 보지 않는다. 그래서 레지스터만 쓰는 루프에서는 특허보다 너그럽다(오탐이 더 많을 수 있다).

| streamcluster 8코어, 2 ms, 감지만 | Wells (mode 1)* | 제안 (mode 2)* | 특허 (mode 3) | 제안 + polling (mode 4) |
|---|---|---|---|---|
| 정답 spin back-edge | 6,962,572 | 5,312,136 | 4,286,124 | 확인 중 |
| 그중 감지된 루프에서 돈 것 | 0 (0%) | 5,281,763 (99.4%) | 4,285,668 (**99.99%**) | (**99.50%**) |
| barrier 밖 back-edge (사용자 코드) | 12,229 | 9,557 | 10,316 (20) | 12,753 (0) |

\* mode 1, 2는 TranserZ의 기존 실행(`p2_runs.csv`, 같은 설정).

→ 특허 규칙도 우리 루프를 잡는다. "카운터가 증가하는 spin을 잡는 규칙"은 새롭다고 주장할 수 없다.

### 1-3. 동작 비교: 특허의 "코어 끄기 + 상태 맞추기" vs 우리 "늦추기"

- 특허의 동작은 **시간을 보존한다.** 깨울 때 카운터를 "끄지 않았다면 됐을 값"으로 맞춘다. 그래서 barrier spin은 원래와 같은 시각(35,000번째 반복 시각)에 끝나고, 스레드는 원래와 같은 시각에 futex로 잠든다.
- 그러면 streamcluster의 진짜 문제(너무 빨리 잠듦 → 늦게 깨어남 → 연쇄 지연, 잠든 비율 15–16%)는 그대로 남는다. 특허는 spin하는 동안의 전력만 줄인다.
- 우리 동작은 반대로 **시간을 바꾼다.** 반복을 늦추면 35,000번이 약 1.7 ms가 되어 잠들지 않는다. 이득(시간 −38%)은 여기서 나온다.

실험 (streamcluster 8코어, ROI 전체):

| 구성 | 감지 | 동작 | ROI 시간 | 에너지 | 평균 전력 | 최고 온도 | 잠든 비율 |
|---|---|---|---|---|---|---|---|
| Baseline (9회 평균, 기존) | - | - | 86.6 ms | 3.31 J | ~38 W | ~55.0 °C | 15–16% |
| 특허식 동작 (추정) | 특허 | 코어 끄기, 시간 보존 | 확인 중 | 확인 중 | | | |
| 특허 감지 + 늦추기 | 특허 | 늦추기 140 | 확인 중 | | | | |
| 제안 + 늦추기 (기존 r1/r2) | 제안 | 늦추기 140 | 53.9 ms | 2.04 J | ~38 W | ~54.9 °C | ~4% |
| 제안 + polling + 늦추기 | mode 4 | 늦추기 140 | 확인 중 | | | | |

특허식 동작의 추정 방법 (`problem2/scripts/nxp_estimate.py`):
- gem5에서 "건너뛴 반복의 카운터 값을 써 넣기"를 직접 흉내 내기는 어렵다. 대신 특허 규칙으로 감지만 한 실행(시간은 baseline과 같은 실행)을 쓴다.
- 코어마다 감지된 루프에서 보낸 사이클(`spinArmedCycles`)을 busy에서 idle(quiesce)로 옮긴다. 그 코어의 다른 활동량도 같은 비율로 줄인 뒤 McPAT/HotSpot을 다시 돌린다.
- 한계: L1 캐시 활동은 그대로 두었다(절감을 조금 적게 잡는다). 코어를 끄고 켜는 비용과 상태를 다시 계산하는 비용은 넣지 않았다(절감을 많게 잡는다). 즉 특허 쪽에 유리한 추정이다.
- 2 ms 짧은 실행 기준으로 감지된 spin은 busy 사이클의 59%였다.

### 1-4. 보고서에 쓸 주장 (제안)

- "카운터 spin을 감지하는 규칙" 자체는 NXP 특허에 이미 있다. 관련 연구에 명시하고 우리 기여에서 뺀다.
- 우리 기여는 **spin-then-block 대기에서 감지 후의 동작**이다.
  - 기존 방식(특허의 코어 끄기, Wells의 스케줄러 양보)은 "spin을 없애거나 싸게" 만든다. 시간은 그대로 두거나 더 빨리 잠들게 한다.
  - 횟수로 정한 spin 한도에서는 이것이 오히려 문제다. 우리는 spin을 늦춰서 한도를 시간으로 늘린다. 소프트웨어를 고치지 않고 너무 빨리 잠드는 문제를 푼다.
- 특허 감지 + 늦추기 실행이 제안 + 늦추기와 비슷하게 나오면, 이득이 감지 규칙이 아니라 동작에서 온다는 직접 근거가 된다.

## 2. 오탐 실험

### 2-1. 마이크로벤치마크 fpbench (1코어)

`problem2/bench/fpbench.cpp`: 게스트 안에서 PARSEC과 같은 gcc 옵션(-O3)으로 빌드한다(-O0 함수는 `optimize("O0")` 속성). 커널마다 noinline 함수로 두고 `nm` 주소로 감지된 back-edge를 커널에 매핑한다. 커널별 시간은 TSC로 잰다.

| 커널 | 내용 | Wells (1) | 제안 (2) | 특허 (3) | 제안+polling (4) |
|---|---|---|---|---|---|
| k1_reg_lcg | 레지스터만 쓰는 난수 계산 | O 3.91× | O 3.91× | O 3.92× | △ 1.00× |
| k2_volatile_counter | volatile 카운터 + 레지스터 계산 | . 1.00× | O 35.15× | O 35.51× | . 1.00× |
| k3_o0_linear | -O0, 스택 변수 선형 증가 (`x += 3`) | . 1.01× | O 17.92× | O 18.13× | O 17.92× |
| k4_o0_nonlinear | -O0, 비선형 갱신 (`x = x*31 + i`) | . 1.00× | . 1.00× | . 1.00× | . 1.00× |
| k5_array | 16 KiB 배열 갱신 | . 1.00× | . 1.01× | . 0.99× | . 1.00× |
| k6_small_table | 4칸 표를 읽는 누적 (store 없음) | O 6.71× | O 6.70× | . 0.99× | O 6.70× |
| k7_o0_sum_const | -O0, 같은 칸을 반복해서 더함 | . 1.00× | O 24.00× | O 24.18× | O 23.99× |
| w1_spin_reg (진짜 대기) | flag 대기, 레지스터 카운터 | O 9.12× | O 9.11× | O 9.15× | O 9.09× |
| w2_spin_volatile (진짜 대기) | flag 대기, volatile 카운터 (= barrier) | . 1.00× | O 35.50× | O 35.75× | O 35.49× |

O = 감지됨(감지만 한 실행), 배수 = 늦추기 140을 켰을 때 baseline 대비 커널 시간.
△ = 감지만 한 실행에서 한 번 기록됐지만 늦추기 실행에서는 느려지지 않음. 커널이 바뀌는 경계의 창(앞 커널의 load가 섞인 창)에서 한 번 판정된 것으로 보인다.

읽는 법:
- 진짜 대기 w1, w2: 제안·특허·mode 4는 둘 다 잡는다. Wells는 w2(우리 barrier와 같은 꼴)를 못 잡는다.
- 계산 루프 7개 중 잘못 잡은 수: Wells 2, 제안 5, 특허 4, mode 4 3.
  - 제안은 Wells가 잡던 오탐(k1, k6)을 그대로 갖고, 카운터 허용 때문에 3개(k2, k3, k7)가 더 생긴다.
  - 특허는 k6를 안 잡는다(load 주소가 반복마다 바뀜). 대신 k1을 잡는다. 레지스터 계산을 검사하지 않은 우리 구현 때문일 수 있다.
- 오탐의 비용이 크다. 늦추기는 반복마다 140 cycle을 더하므로, 반복이 짧은 루프일수록 많이 느려진다(4–35배).
  - 특허의 동작(시간 보존)이었다면 오탐이어도 시간 손해는 없다. 우리 동작이 오탐에 더 취약하다는 점은 보고서의 한계로 적어야 한다.
- 레지스터 카운터 spin(w1)은 Wells도 잡는다. "카운터가 메모리에 있는 경우"(w2)만 우리 개선이 필요하다는 기존 분석과 맞다.

### 2-2. 개선: polling 조건 (mode 4)

- 규칙: mode 2와 같고, 창 안에 "창 안의 어떤 store도 쓰지 않는 주소를 읽는 load"가 하나 이상 있어야 spin으로 본다.
  - 대기 루프는 다른 코어가 바꿀 값(flag, lock)을 읽는다. 자기 카운터만 읽고 쓰는 루프나 레지스터만 쓰는 루프는 기다리는 대상이 없다.
  - 하드웨어 비용: load 주소 8개를 담는 CAM 하나와, 창 끝에서 store CAM 주소와 비교하는 비교기.
- 결과:
  - 빠진 오탐: k1(load 없음), k2(카운터만 읽음).
  - 남은 오탐: k3(루프 한도 n을 매번 메모리에서 읽음), k6, k7(표를 읽음). 이 load들은 "기다리는 값"과 구분되지 않는다.
  - barrier 재현율: 99.50% (2 ms 감지만). 사용자 코드 오탐 0.
  - fpbench 전체 시간: 제안 44.0 ms → mode 4 39.4 ms (baseline 24.2 ms).
- 남은 오탐을 더 줄이는 방향(구현 안 함): polling 대상이 다른 코어와 공유되는 줄인지 확인하기. barrier flag와 lock은 다른 코어가 쓰는 줄이고, k3/k6/k7의 load는 자기 코어만 쓰는 줄이다. 캐시 줄의 coherence 상태(다른 코어에서 받아 온 줄인지)로 구분할 수 있다.

### 2-3. PARSEC에서 감지된 곳 (8코어, 2 ms, 감지만)

| 실행 | 감지된 루프 수 | barrier 밖 back-edge (사용자) | 감지된 PC |
|---|---|---|---|
| canneal, 특허 | 7 | 43,592 (0) | try_to_wake_up, queued_spin_lock_slowpath ×2, rwsem_spin_on_owner, ktime_get, ktime_get_update_offsets_now, delay_loop |
| canneal, mode 4 | 2 | 0 (0) | rwsem_spin_on_owner, get_page_from_freelist |
| streamcluster, 특허 | 4 | 10,316 (20) | libc 루프 1곳, try_to_wake_up, queued_spin_lock_slowpath, ktime_get |
| streamcluster, mode 4 | 5 | 12,753 (0) | try_to_wake_up, queued_spin_lock_slowpath ×2, ktime_get, get_page_from_freelist |
| blackscholes, 특허 | 3 | 4,736 (26) | libc 루프 (프로세스 2개), queued_spin_lock_slowpath |
| blackscholes, mode 4 | 6 | 9,089 (0) | try_to_wake_up, queued_spin_lock_slowpath ×3, unmap_page_range, n_tty_write |
| freqmine, 특허 | 4 | 5,753 (26) | libc 루프 (프로세스 2개), queued_spin_lock_slowpath, ktime_get_update_offsets_now |
| freqmine, mode 4 | 1 | 2,447 (0) | queued_spin_lock_slowpath |

커널 PC 분류 (이번 실행 + TranserZ의 mode 2 실행):

| 분류 | 함수 | 이유 |
|---|---|---|
| 진짜 대기 | queued_spin_lock_slowpath, rwsem_spin_on_owner, try_to_wake_up(+0xdf, `p->on_cpu` 대기), ktime_get / ktime_get_update_offsets_now (seqlock 재시도), delay_loop (udelay), smp_call_function_* (IPI 대기) | 다른 코어가 바꿀 값을 읽으며 기다린다 |
| 오탐 | get_page_from_freelist, unmap_page_range, free_pages_and_swap_cache, change_protection, release_pages, ext4_search_dir, n_tty_write, __crc32c_le, jbd2_* | 짧은 계산·탐색 루프. 반복 안에서 store가 적고 load 주소가 몇 개뿐이다 |

- 사용자 코드에서 잡힌 것은 특허 규칙의 libc 루프 1곳뿐이다. 모든 프로그램에서 같은 페이지 오프셋(0xad0)이고, 실행당 back-edge 20–26개라 영향이 없다. mode 4는 4개 벤치마크 모두 사용자 코드 0건이다.
- 커널 오탐 비용 상한은 TranserZ 메모처럼 back-edge 수 × 140 cycle로 계산한다. 2 ms 실행 기준 전체 cycle의 1% 미만이다.
- PARSEC 4개를 ROI 전체로 돌린 시간·전력 비교(실측 손해)는 임형준의 회귀 실험과 겹친다. 그 결과를 쓴다.

## 3. 남은 일

- streamcluster 전체 실행 3개(특허 감지만, 특허 + 늦추기, mode 4 + 늦추기)를 마치고 §1-3 표를 채운다. 특허 감지만 한 실행에 `nxp_estimate.py`를 적용해 특허식 동작의 전력·온도를 낸다.
- 반복 측정: 지금은 구성마다 1회다. 시간이 되면 2회째를 돌린다.

## 진행 기록

- tools/가 root 소유라 `git worktree`를 못 만들었다. tools/gem5 소스를 `tools_p2/gem5_p2`로 복사하고 패치를 적용해 빌드했다(`P2DIR=tools_p2/gem5_p2`). `.gitignore`에 추가했다.
- fpbench 첫 실행: ROI가 약 2 ms로 짧아서 KVM → O3 전환 전에 커널이 끝났다. ROI 시작 뒤 20 ms를 쉬게 해서 고쳤다. 출력도 ROI가 끝난 뒤 한 번에 찍는다(ROI 안에서 찍으면 시리얼 출력이 사라졌다).
- 19:00에 8코어 5개 + 1코어 2개를 동시에 돌렸더니 6개가 부팅 중에 멈췄다(`*_hang0`). 동시 3개, 시작 간격 3분으로 다시 돌렸다(`run_queue.sh`의 `STAGGER`).
