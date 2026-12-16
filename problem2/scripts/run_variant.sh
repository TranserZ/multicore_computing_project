#!/usr/bin/env bash
# P2 확인 실험 1회: gem5 -> 기존 파이프라인(--skip-gem5 --no-record)
# 사용: [GEM5=orig|p2] [DISK=parsec.img] [WIDTH=4] run_variant.sh <name> <benchmark> <cores> [gem5_config args...]
#   GEM5=orig : 원본 tools/gem5 + problem1 config (기본)
#   GEM5=p2   : tools/gem5_p2 + problem2 config (configs/gem5_config_p2.py) (--spin-* 옵션 사용 가능)
set -euo pipefail
PROJ="$(cd "$(dirname "$0")/../.." && pwd)"
NAME=$1; BENCH=$2; CORES=$3; shift 3
GEM5=${GEM5:-orig}; DISK=${DISK:-parsec.img}; WIDTH=${WIDTH:-4}
# P2DIR: P2 gem5 위치 (프로젝트 기준 상대 경로). tools/가 root 소유라 worktree를 못 만들 때 바꾼다.
P2DIR=${P2DIR:-tools/gem5_p2}
if [[ $GEM5 == p2 ]]; then BIN=/proj/$P2DIR/build/X86/gem5.opt; CFG=/proj/problem2/configs/gem5_config_p2.py
else BIN=/proj/tools/gem5/build/X86/gem5.opt; CFG=/proj/problem1/configs/gem5_config.py; fi
# waitbench (마이크로벤치마크)는 P2 config에만 있다. 원본 gem5로 돌릴 때도 P2 config를 쓴다
# (P2 기능이 모두 꺼져 있으면 P2 파라미터를 설정하지 않으므로 원본 gem5에서도 동작한다).
[[ $BENCH == waitbench || $BENCH == fpbench || $BENCH == fpsuite ]] && CFG=/proj/problem2/configs/gem5_config_p2.py
mkdir -p "$PROJ/out/$NAME/gem5"
echo "GEM5=$GEM5 DISK=$DISK WIDTH=$WIDTH args=$*" > "$PROJ/out/$NAME/variant.txt"
docker run --rm --name "p2run_$NAME" -u "$(id -u):$(id -g)" -e HOME=/tmp -v "$PROJ:/proj" -w /proj \
  --device /dev/kvm --group-add "$(stat -c %g /dev/kvm)" \
  ghcr.io/gem5/ubuntu-24.04_all-dependencies:v25-1 \
  $BIN -d "/proj/out/$NAME/gem5" $CFG --benchmark "$BENCH" --cores "$CORES" --width "$WIDTH" \
  --kernel /proj/tools/resources/vmlinux-4.19.83 --disk "/proj/tools/resources/$DISK" "$@" \
  > "$PROJ/out/$NAME/gem5_stdout.log" 2>&1
G=$PROJ/out/$NAME/gem5
if [[ -f $G/stats_roi.txt ]]; then mv "$G/stats.txt" "$G/stats_full.txt"; mv "$G/stats_roi.txt" "$G/stats.txt"; fi
[[ "$*" == *roi-max-ms* ]] && exit 0
# 파이프라인은 PARSEC 이름만 받는다. waitbench는 이름표로 streamcluster를 넘기고 결과의 이름을 고친다.
PB=$BENCH; [[ $BENCH == waitbench || $BENCH == fpbench || $BENCH == fpsuite ]] && PB=streamcluster
python3 "$PROJ/problem1/scripts/run_whole_pipeline.py" --benchmark "$PB" --cores "$CORES" \
  --width "$WIDTH" --name "$NAME" --skip-gem5 --no-record > "$PROJ/out/$NAME/pipeline.log" 2>&1
if [[ $BENCH == waitbench || $BENCH == fpbench || $BENCH == fpsuite ]]; then
  python3 - "$PROJ/out/$NAME/result.json" "$*" "$BENCH" <<'PY'
import json, sys
p = sys.argv[1]; r = json.load(open(p))
r["config"]["benchmark"] = sys.argv[3]; r["config"]["variant_args"] = sys.argv[2]
json.dump(r, open(p, "w"), indent=2)
PY
fi
