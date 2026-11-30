# Problem 2: spin-wait 감지와 fetch 늦추기

- **기존 기법 (Original):** Wells 등 PACT'06의 spin 감지기. 1024개 명령을 하나의 판정 창으로 보고, 창 안에서 새 store와 새 load가 각각 8개 미만이면 spin으로 판정한다. store는 (주소, 값)이 새로우면 새 store로 센다.
- **제안 (Proposed):** 카운터를 허용하는 감지기. 같은 주소에 일정한 간격으로 늘어나는 값을 쓰는 store는 새 store로 세지 않는다. 그래서 PARSEC barrier처럼 카운터를 메모리에 두는 spin 루프도 잡는다.
- **조치 (I1):** spin으로 판정된 창의 마지막 뒤로 가는 분기(back-edge)를 기억해 둔다. 이 분기를 fetch할 때마다 fetch를 140 cycle 멈춘다.

## 폴더 구조

```
problem2/
├── changes/spin_detect.patch      gem5 v25.1.0.1에 대한 diff (감지기, fetch 늦추기, oracle 늦추기, 통계)
├── configs/gem5_config_p2.py      problem1 설정 + P2 옵션 + waitbench
├── bench/waitbench.cpp            대기 길이를 조절하는 마이크로벤치마크 (PARSEC barrier 사용)
├── scripts/
│   ├── run_variant.sh             실행 1회: gem5 → 기존 P1 파이프라인 (McPAT, HotSpot)
│   ├── run_wb_sweep.sh            waitbench 대기 길이 실험 (7개 대기 길이 × base/sw/i1)
│   ├── make_spin_images.sh        SW 비교용 디스크 이미지 (barrier spin 한도 1.68M, 0)
│   ├── collect_results.py         out/ → results/*.csv
│   ├── summ.py, wbstat.py         실행 결과 빠른 요약 (터미널 출력)
│   └── sym.py                     커널 PC → 함수 이름 (오감지 위치 확인용)
├── results/
│   ├── p2_runs.csv                실행 1개 = 1줄
│   └── wb_rounds.csv              waitbench 라운드별 대기/탈출 시간 (µs)
└── notes/                         조사와 분석 메모 (보고서 원고 아님)
```

## 준비

P1 환경(`./setup.sh`) 위에 P2용 gem5를 따로 빌드한다. 팀이 쓰는 `tools/gem5`는 바꾸지 않는다.

```bash
cd tools/gem5
git worktree add ../gem5_p2 v25.1.0.1
cd ../gem5_p2 && git apply ../../problem2/changes/spin_detect.patch
# setup.sh와 같은 Docker 이미지로 빌드 (build/X86/gem5.opt)
docker run --rm -u "$(id -u):$(id -g)" -e HOME=/tmp -v "$PWD:$PWD" -w "$PWD" \
  ghcr.io/gem5/ubuntu-24.04_all-dependencies:v25-1 scons build/X86/gem5.opt -j"$(nproc)"
cd ../..
problem2/scripts/make_spin_images.sh     # SW 비교를 할 때만 필요
```

## 실행

```bash
# 사용: [GEM5=orig|p2] [DISK=parsec.img] problem2/scripts/run_variant.sh <이름> <벤치마크> <코어 수> [옵션...]
# 결과: out/<이름>/ (result.json, gem5/stats.txt ...). runs.csv(P1)에는 기록하지 않는다.

R=problem2/scripts/run_variant.sh
GEM5=orig $R p2_sc_base   streamcluster 8                                        # Baseline (원본 gem5)
GEM5=p2   $R p2_sc_wells  streamcluster 8 --spin-detector 1 --spin-detect-throttle 140   # Original
GEM5=p2   $R p2_sc_i1     streamcluster 8 --spin-detector 2 --spin-detect-throttle 140   # Proposed (I1)
GEM5=p2   $R p2_sc_oracle streamcluster 8 --spin-oracle-throttle 140             # 상한: barrier 루프 PC를 미리 알려 줌
DISK=parsec_spin1680k.img $R p2_sc_sw streamcluster 8                            # SW: spin 한도 늘리기

# 감지만 하고 늦추지 않기 (2 ms만 시뮬레이션, McPAT/HotSpot 생략)
GEM5=p2 $R p2_sc_det2 streamcluster 8 --spin-detector 2 --roi-max-ms 2

# waitbench 대기 길이 실험 (동시에 3개까지. 4개 이상이면 guest 부팅이 멈출 수 있음)
PFX=p2wb3 REPS=2 problem2/scripts/run_wb_sweep.sh

python3 problem2/scripts/collect_results.py   # results/*.csv 다시 만들기
```

| P2 옵션 | 뜻 | 기본값 |
|---|---|---|
| `--spin-detector` | 0 끔, 1 Wells (Original), 2 카운터 허용 (Proposed) | 0 |
| `--spin-detect-throttle` | 감지된 back-edge를 fetch할 때 멈추는 cycle 수 (0이면 감지만) | 0 |
| `--spin-detect-window`, `--spin-detect-threshold` | 판정 창 크기(명령 수), 새 load/store 한도 | 1024, 8 |
| `--spin-oracle-throttle` | barrier spin 루프 PC를 알고 늦추는 oracle (상한 비교용) | 0 |
| `--wb-args` | waitbench `T R BASE EXTRA` (스레드, 라운드, 기본 작업, 늦는 스레드의 추가 작업) | `8 10 50 200` |
| `--wb-spinmax` | waitbench barrier의 spin 한도 (35000 = PARSEC 원래 값) | 35000 |

- P2 옵션이 모두 꺼져 있으면 설정 파일이 P2 파라미터를 건드리지 않는다. 그래서 waitbench는 원본 gem5에서도 돌릴 수 있다.
- 모든 실행의 구성: 8코어 O3, width 4, ROB 128, 3 GHz, PARSEC simsmall (P1과 같다).

## 결과 파일

`results/p2_runs.csv`의 `variant` 열 값:

| 값 | 뜻 |
|---|---|
| `baseline` | 원본 gem5 |
| `p2_off` | P2 gem5, 기능 모두 끔 (원본과 같은지 확인용) |
| `oracle_throttle` | oracle 늦추기 |
| `detect_only_wells`, `detect_only_proposed` | 감지만 함 (늦추지 않음) |
| `original_wells_throttle`, `proposed_i1` | 감지하고 늦추기 |
| `sw_spinmax`, `sw_spin0` | SW spin 한도 변경 (1.68M, 0) |

- `group` 열은 실험 묶음이다.
  - `p2probe`: oracle 상한
  - `p2chk`: 감지기 확인 3항목
  - `p2wb2`: 대기 길이 실험 1회
  - `p2wb3`: 대기 길이 실험 2회 반복 + 라운드별 기록
- `completed=0`은 `--roi-max-ms`로 일부만 시뮬레이션한 실행이다 (전력과 온도 없음).
- `wb_rounds.csv`에는 `p2wb3`만 들어 있다. 그 전 실행의 라운드 기록은 측정 실행이 아니라 warm-up 실행의 것이라 뺐다.
