#!/usr/bin/env bash
# 대기 길이 sweep: waitbench × {base, sw, i1}. 동시에 3개까지, 부팅 멈춤은 30분 뒤 자동 재시도(1회).
# 사용: [PFX=p2wb3] [REPS=2] run_wb_sweep.sh  (out/<PFX>_<wait>_<variant>_r<k> 에 저장)
set -uo pipefail
cd "$(dirname "$0")/../.."
R=problem2/scripts/run_variant.sh
# 이름  T R BASE EXTRA   (1 sweep ≈ 1.3 µs, 1차 sweep p2wb_* 실측 기준)
POINTS=(
  "w10us  8 300 20 8"
  "w100us 8 100 20 77"
  "w300us 8 40 20 230"
  "w1ms   8 16 20 770"
  "w2ms   8 8 20 1540"
  "w3ms   8 8 20 2300"
  "w10ms  8 4 20 7700"
)
run_one() {  # name variant wbargs
  local name=$1 var=$2 wb=$3 try
  for try in 1 2; do
    case $var in
      base) (GEM5=orig $R "$name" waitbench 8 --wb-args "$wb") & ;;
      sw)   (GEM5=orig $R "$name" waitbench 8 --wb-args "$wb" --wb-spinmax 1680000) & ;;
      i1)   (GEM5=p2 $R "$name" waitbench 8 --wb-args "$wb" --spin-detector 2 --spin-detect-throttle 140) & ;;
    esac
    local pid=$! c=out/$name/gem5/board.pc.com_1.device t=0
    while kill -0 $pid 2>/dev/null; do
      sleep 30; t=$((t+30))
      if (( t >= 1800 )) && ! grep -q "Entering ROI" "$c" 2>/dev/null; then
        echo "$name: boot hang, retry"; docker stop "p2run_$name" >/dev/null 2>&1
        wait $pid; rm -rf "out/${name}_hang$try"; mv "out/$name" "out/${name}_hang$try"; continue 2
      fi
    done
    wait $pid; echo "$name: exit $?"; return
  done
}
jobs_list=()
for k in $(seq 1 ${REPS:-1}); do for p in "${POINTS[@]}"; do for v in base sw i1; do set -- $p; jobs_list+=("${PFX:-p2wb2}_${1}_${v}_r$k|$v|$2 $3 $4 $5"); done; done; done
for j in "${jobs_list[@]}"; do
  IFS='|' read -r n v a <<<"$j"
  [[ -f out/$n/result.json ]] && { echo "$n: skip (done)"; continue; }
  while (( $(jobs -rp | wc -l) >= 3 )); do sleep 20; done
  run_one "$n" "$v" "$a" &
  sleep 60
done
wait; echo ALL DONE
