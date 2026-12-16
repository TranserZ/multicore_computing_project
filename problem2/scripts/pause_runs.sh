#!/usr/bin/env bash
# 돌고 있는 P2 실험을 일시정지 / 재개한다. 사용: pause_runs.sh pause|resume|status
# 컨테이너(p2run_*)는 docker pause로 얼리고, 실행 목록 스크립트도 같이 멈춘다(부팅 멈춤 타이머가 안 가게).
# 부팅(KVM) 중인 실행이 있으면 ROI에 들어갈 때까지 기다렸다가 얼린다.
cd "$(dirname "$0")/../.."
Q() { pgrep -f '^bash problem2/scripts/run_queue.sh|^problem2/scripts/run_queue.sh|^bash .*/run_queue.sh'; }
C() { docker ps --filter name=p2run_ --filter "status=$1" --format '{{.Names}}'; }
case $1 in
pause)
  p=$(Q); [[ -n $p ]] && kill -STOP $p          # 새 실행이 시작되지 않게 먼저 멈춘다
  for c in $(C running); do
    log=out/${c#p2run_}/gem5_stdout.log; t=0
    while ! grep -q '^\[ROI\] begin' "$log" 2>/dev/null && (( t < 40 )) && docker ps -q --filter "name=^$c\$" | grep -q .; do sleep 2; t=$((t+2)); done
    docker pause "$c" >/dev/null 2>&1 && echo "paused $c"
  done ;;
resume)
  for c in $(C paused); do docker unpause "$c" >/dev/null && echo "resumed $c"; done
  p=$(Q); [[ -n $p ]] && kill -CONT $p ;;
esac
echo "running: $(C running | xargs)"; echo "paused: $(C paused | xargs)"; echo "queue: $(ps -o stat= -p "$(Q | paste -sd,)" 2>/dev/null | xargs)"
