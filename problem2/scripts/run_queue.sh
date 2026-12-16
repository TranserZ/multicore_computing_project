#!/usr/bin/env bash
# 실행 목록 파일을 동시에 MAXJ개씩 돌린다. 부팅 멈춤은 30분 뒤 1회 재시도. 끝난 실행은 건너뛴다.
# 사용: [MAXJ=3] [STAGGER=60] [P2DIR=tools_p2/gem5_p2] run_queue.sh <목록 파일>
# 목록 한 줄: <이름> <orig|p2> <벤치마크> <코어 수> [gem5 옵션...]     (# 은 주석)
set -uo pipefail
cd "$(dirname "$0")/../.."
R=problem2/scripts/run_variant.sh
MAXJ=${MAXJ:-3}

done_run() {  # 이름 옵션...: 짧은 실행은 stats.txt, 전체 실행은 result.json이 있으면 끝난 것
  local n=$1; shift
  if [[ "$*" == *roi-max-ms* ]]; then [[ -s out/$n/gem5/stats.txt ]]
  else [[ -f out/$n/result.json ]]; fi
}

run_one() {  # 이름 gem5 벤치마크 코어 옵션...
  local name=$1 g=$2 b=$3 c=$4; shift 4
  local try
  for try in 1 2 3 4; do
    (GEM5=$g $R "$name" "$b" "$c" "$@") &
    local pid=$! con=out/$name/gem5/board.pc.com_1.device t=0
    while kill -0 $pid 2>/dev/null; do
      sleep 30; t=$((t + 30))
      if (( t >= ${HANG_S:-1800} )) && ! grep -q '^\[ROI\] begin' out/$name/gem5_stdout.log 2>/dev/null; then
        echo "$(date +%T) $name: boot hang, retry"
        docker stop "p2run_$name" >/dev/null 2>&1; wait $pid
        rm -rf "out/${name}_hang$try"; mv "out/$name" "out/${name}_hang$try"
        continue 2
      fi
    done
    wait $pid; echo "$(date +%T) $name: exit $?"; return
  done
}

while read -r line; do
  [[ -z "${line// }" || $line == \#* ]] && continue
  set -- $line
  if done_run "$1" "${@:5}"; then echo "$1: skip (done)"; continue; fi
  while (( $(jobs -rp | wc -l) >= MAXJ )); do sleep 20; done
  echo "$(date +%T) start $1"
  run_one "$@" &
  if [[ ${BOOTWAIT:-0} == 1 ]]; then
    # 부팅(KVM)은 한 번에 하나만. 앞 실행이 ROI에 들어가거나 끝나면 다음을 시작한다 -> 동시 실행 수를 늘려도 된다
    job=$!; log=out/$1/gem5_stdout.log; sleep 10
    while kill -0 $job 2>/dev/null && ! grep -q '^\[ROI\] begin' "$log" 2>/dev/null; do sleep 3; done
  else
    sleep ${STAGGER:-60}   # 부팅이 겹치면 멈추기 쉬워서 시작 간격을 둔다
  fi
done < "$1"
wait; echo "$(date +%T) ALL DONE"
