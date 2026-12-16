#!/usr/bin/env python3
"""
제안 감지기(I1: 카운터 허용 감지기 + fetch 늦추기)를 코어 수 x width x 벤치마크 전체에 돌린다.

  - I1: 4개 벤치마크 x 코어 1/4/8 x width 2/4/8 = 36개
    (GEM5=p2, --spin-detector 2 --spin-detect-throttle 140)
  - 기준선: Problem 1 기록(problem1/results/runs.csv)에 없는 조합만 돌린다 (8코어 width 2, 8).
    P2 gem5에서 기능을 모두 끈 상태로 돌린다 (원본과 같다는 것은 p2chk에서 확인함).
  - 결과는 out/p2sweep_<벤치마크>_c<코어>_w<width>_<i1|base>[_r<k>]/. result.json이 있으면 건너뛴다.
    --reps 3이면 첫 실행(접미사 없음)에 _r2, _r3를 더 돌린다.
  - --all-base: Problem 1 기록이 있는 조합도 이 컴퓨터에서 기준선을 돌린다 (같은 컴퓨터끼리 비교).
  - 순서: --first 벤치마크 -> 나머지 감지기 실행과 Problem 1에 없는 기준선
    -> Problem 1에 있는 조합의 기준선. 같은 단계 안에서는 오래 걸리는 것부터
    (Problem 1 기록의 gem5 실행 시간 기준).
  - KVM 부팅이 가끔 멈춘다. --boot-timeout-min 안에 측정 구간(ROI)에 들어가지 못하면 그 컨테이너만
    멈추고, 폴더를 <이름>_hang<k>로 옮긴 뒤 다시 돌린다 (collect_results.py는 _hang 폴더를 뺀다).

사용:
  run_sweep.py                  전체 (기본 동시 6개)
  run_sweep.py --dry-run        실행할 목록과 예상 시간만 출력
  run_sweep.py -j 4 --only streamcluster
  run_sweep.py -j 4 --cores 4 8 --reps 3 --all-base --first streamcluster
"""

import argparse
import csv
import os
import re
import shutil
import subprocess
import sys
import time

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJ = os.path.abspath(os.path.join(SCRIPT_DIR, "..", ".."))
OUT = os.path.join(PROJ, "out")
RUN_VARIANT = os.path.join(SCRIPT_DIR, "run_variant.sh")
BENCHES = ["blackscholes", "canneal", "freqmine", "streamcluster"]
CORES = [1, 4, 8]
WIDTHS = [2, 4, 8]
I1_ARGS = ["--spin-detector", "2", "--spin-detect-throttle", "140"]


def p1_records(path):
    """Problem 1 기록: (벤치마크, 코어, width) -> (ROI ms 평균, gem5 실행 분 평균, 횟수)."""
    acc = {}
    for r in csv.DictReader(open(path)):
        if (r["rob"], r["iq"], r["lq"], r["sq"], r["l2"], r["size"]) != ("128", "64", "32", "32",
                                                                         "2MiB", "simsmall"):
            continue
        k = (r["benchmark"], int(r["cores"]), int(r["width"]))
        acc.setdefault(k, []).append((float(r["roi_ms"]), float(r["gem5_host_min"])))
    return {k: (sum(a for a, _ in v) / len(v), sum(b for _, b in v) / len(v), len(v))
            for k, v in acc.items()}


def jobs(rec, only, cores=CORES, reps=1, all_base=False, first=(), prefix="p2sweep", extra=()):
    out = []
    for b in BENCHES:
        if only and b not in only:
            continue
        for c in cores:
            for w in WIDTHS:
                est = rec.get((b, c, w), rec.get((b, c, 4), (0, 60, 0)))[1]
                in_p1 = (b, c, w) in rec
                for r in range(1, reps + 1):
                    sfx = "" if r == 1 else f"_r{r}"
                    out.append(dict(name=f"{prefix}_{b}_c{c}_w{w}_i1{sfx}", bench=b, cores=c,
                                    width=w, args=I1_ARGS + list(extra), est=est,
                                    tier=0 if b in first else 1))
                    if all_base or not in_p1:
                        out.append(dict(name=f"{prefix}_{b}_c{c}_w{w}_base{sfx}", bench=b,
                                        cores=c, width=w, args=list(extra), est=est,
                                        tier=0 if b in first else (2 if in_p1 else 1)))
    return sorted(out, key=lambda j: (j["tier"], -j["est"]))


def done(name):
    return os.path.exists(os.path.join(OUT, name, "result.json"))


def roi_started(name):
    try:
        return "[ROI] begin" in open(os.path.join(OUT, name, "gem5_stdout.log"),
                                     errors="replace").read()
    except OSError:
        return False


def adopted_alive(name):
    """이전 실행기가 시작해 아직 돌고 있는 실행인가 (run_variant.sh 프로세스가 살아 있는가)."""
    r = subprocess.run(["pgrep", "-f", f"run_variant.sh {name} "], capture_output=True)
    return r.returncode == 0


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-j", "--jobs", type=int, default=6,
                    help="동시 실행 수. 실행 중에 out/p2_logs/sweep_jobs 파일에 숫자를 쓰면 바뀐다")
    ap.add_argument("--stagger-sec", type=float, default=90,
                    help="실행을 시작하는 간격 (KVM 부팅이 겹치지 않게)")
    ap.add_argument("--boot-timeout-min", type=float, default=12)
    ap.add_argument("--tries", type=int, default=3)
    ap.add_argument("--only", nargs="*", default=[])
    ap.add_argument("--cores", nargs="*", type=int, default=CORES)
    ap.add_argument("--reps", type=int, default=1, help="조합마다 실행 횟수 (r1, r2, ...)")
    ap.add_argument("--all-base", action="store_true",
                    help="Problem 1 기록이 있는 조합도 이 컴퓨터에서 기준선을 돌린다")
    ap.add_argument("--first", nargs="*", default=[], help="먼저 돌릴 벤치마크")
    ap.add_argument("--pin", action="store_true",
                    help="진단용: 스레드를 코어에 고정해서 돌린다 (이름 p2pin_..., --pin-threads)")
    ap.add_argument("--match", default="", help="이름이 이 정규식에 맞는 실행만 돌린다")
    ap.add_argument("--p1-csv", default=os.path.join(PROJ, "problem1", "results", "runs.csv"),
                    help="Problem 1 실행 기록. 이 브랜치의 것은 4코어 width 실험(PR #6) 이전 것이라 "
                         "main의 최신 runs.csv를 넘겨야 기준선이 빠짐없이 잡힌다")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    rec = p1_records(args.p1_csv)
    # 이전 실행기가 시작해 아직 돌고 있는 실행은 다시 시작하지 않고, 끝날 때까지 자리를 차지한 것으로 센다
    all_jobs = [j for j in jobs(rec, args.only, args.cores, args.reps, args.all_base, args.first,
                            *(("p2pin", ["--pin-threads"]) if args.pin else ()))
                if re.search(args.match, j["name"])]
    adopted = {j["name"]: time.time() for j in all_jobs
               if not done(j["name"]) and adopted_alive(j["name"])}
    todo = [j for j in all_jobs if not done(j["name"]) and j["name"] not in adopted]
    if adopted:
        print(f"이미 돌고 있는 것 {len(adopted)}개: {', '.join(adopted)}", flush=True)
    print(f"실행할 것 {len(todo)}개, Problem 1 기록 기준 gem5 시간 합 "
          f"{sum(j['est'] for j in todo) / 60:.1f}시간 (동시 실행 전)", flush=True)
    for j in todo:
        print(f"  {j['name']:40s} 예상 {j['est']:6.1f}분", flush=True)
    if args.dry_run or not todo:
        return

    log_dir = os.path.join(OUT, "p2_logs")
    os.makedirs(log_dir, exist_ok=True)
    t0 = time.time()
    running, failed, tries = {}, [], {}
    jobs_file = os.path.join(log_dir, "sweep_jobs")

    def now():
        return f"[{(time.time() - t0) / 60:6.1f}분]"

    def capacity():
        try:
            return max(1, int(open(jobs_file).read().strip()))
        except (OSError, ValueError):
            return args.jobs

    while todo or running or adopted:
        for name in list(adopted):
            if not adopted_alive(name):
                del adopted[name]
                ok = done(name)
                if not ok:
                    failed.append(name)
                print(f"{now()} {'완료' if ok else '실패'}: {name} (이전 실행기가 시작한 것)",
                      flush=True)
        while todo and len(running) + len(adopted) < capacity():
            j = todo.pop(0)
            tries[j["name"]] = tries.get(j["name"], 0) + 1
            env = dict(os.environ, GEM5="p2", WIDTH=str(j["width"]))
            log = open(os.path.join(log_dir, j["name"] + ".log"), "w")
            cmd = ["bash", RUN_VARIANT, j["name"], j["bench"], str(j["cores"])] + j["args"]
            proc = subprocess.Popen(cmd, env=env, stdout=log, stderr=subprocess.STDOUT)
            running[j["name"]] = (proc, log, time.time(), j, False)
            print(f"{now()} 시작: {j['name']}"
                  + (f" ({tries[j['name']]}번째)" if tries[j["name"]] > 1 else ""), flush=True)
            time.sleep(args.stagger_sec)
        for name, (proc, log, started, j, hung) in list(running.items()):
            if proc.poll() is not None:
                log.close()
                del running[name]
                if hung:
                    dst = os.path.join(OUT, f"{name}_hang{tries[name]}")
                    shutil.rmtree(dst, ignore_errors=True)
                    shutil.move(os.path.join(OUT, name), dst)
                    if tries[name] < args.tries:
                        todo.insert(0, j)
                        continue
                ok = done(name)
                if not ok:
                    failed.append(name)
                print(f"{now()} {'완료' if ok else '실패'}: {name} "
                      f"({(time.time() - started) / 60:.1f}분, exit {proc.returncode})", flush=True)
            elif (not hung and time.time() - started > args.boot_timeout_min * 60
                  and not roi_started(name)):
                print(f"{now()} 부팅 멈춤, 다시 시도: {name}", flush=True)
                running[name] = (proc, log, started, j, True)
                subprocess.run(["docker", "stop", "-t", "10", f"p2run_{name}"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(10)
    print(f"전체 {(time.time() - t0) / 60:.1f}분. 실패: {failed or '없음'}", flush=True)


if __name__ == "__main__":
    main()
