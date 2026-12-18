"""P2 실험 결과를 csv 두 개로 모은다 (out/ 는 git에 올리지 않으므로).

  python3 problem2/scripts/collect_results.py

  problem2/results/p2_runs.csv   : 실행 1개 = 1줄 (구성, 성능, 전력, 온도, spin 감지/늦추기 통계)
  problem2/results/wb_rounds.csv : waitbench 실행의 라운드별 대기/탈출 시간 (µs)

구성은 gem5_stdout.log의 command line에서 읽는다 (variant.txt가 없는 초기 실행도 있으므로).
"""
import csv, glob, json, os, re, shlex

PROJ = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
OUT = os.path.join(PROJ, "out")
RES = os.path.join(PROJ, "problem2", "results")

# 넣는 실험 묶음. p2wb(1차 대기 sweep)는 대기 길이 이름표가 실제와 약 2배 달라 뺐다.
GROUPS = ("p2probe", "p2chk", "p2wb2", "p2wb3", "p2sweep")
WB_POINT = re.compile(r"_(w\d+(?:us|ms))_")
REP = re.compile(r"_r(\d+)$")
STAT_KEYS = ("quiesceCycles", "spinThrottledCycles", "spinWindows", "spinDetWindows")


def cmdline(d):
    for line in open(os.path.join(d, "gem5_stdout.log"), errors="replace"):
        if line.startswith("command line:"):
            return shlex.split(line.split(":", 1)[1])
    return None


def opt(args, key, default=None):
    if key not in args:
        return default
    i = args.index(key)
    # --wb-args takes one quoted string, but shlex splits it: take up to the next --option
    vals = []
    for a in args[i + 1:]:
        if a.startswith("--"):
            break
        vals.append(a)
    return " ".join(vals)


def variant(args):
    p2 = "gem5_p2" in args[0]
    disk = os.path.basename(opt(args, "--disk", ""))
    det = int(opt(args, "--spin-detector", 0) or 0)
    dthr = int(opt(args, "--spin-detect-throttle", 0) or 0)
    othr = int(opt(args, "--spin-oracle-throttle", 0) or 0)
    if not p2:
        if "spin1680k" in disk or opt(args, "--wb-spinmax"):
            return "sw_spinmax"
        if "spin0" in disk:
            return "sw_spin0"
        return "baseline"
    if othr:
        return "oracle_throttle"
    if int(opt(args, "--spin-gate", 0) or 0):
        return "patent_gate"
    if det and dthr:
        return {1: "original_wells_throttle", 2: "proposed_i1", 3: "patent_rule_throttle",
                4: "proposed_poll_throttle"}[det]
    if det:
        return {1: "detect_only_wells", 2: "detect_only_proposed", 3: "detect_only_patent",
                4: "detect_only_proposed_poll"}[det]
    return "p2_off"


def stats(d):
    st, sim = {}, None
    f = os.path.join(d, "gem5", "stats.txt")
    if not os.path.exists(f):
        return st, sim
    for line in open(f):
        m = re.match(r"(\S+)\s+([-0-9.e+]+)", line)
        if not m:
            continue
        name = m.group(1)
        if name == "simSeconds" and sim is None:
            sim = float(m.group(2))
        k = name.rsplit(".", 1)[-1]
        if k in STAT_KEYS:
            st[k] = st.get(k, 0) + float(m.group(2))
    return st, sim


def wb_rounds(d, roi_s):
    f = os.path.join(d, "gem5", "board.pc.com_1.device")
    if not os.path.exists(f) or not roi_s:
        return []
    last = open(f, errors="replace").read().split("WB tsc_total ")
    if len(last) < 2:
        return []
    last = last[-1]
    tpu = int(last.split()[0]) / (roi_s * 1e6)  # TSC ticks per µs, from the ROI time
    rows = []
    for m in re.finditer(r"WB r (\d+) skew (\d+) wait (\d+) exit_mean (\d+) exit_max (\d+)\n", last):
        r, *v = map(int, m.groups())
        rows.append([r] + [round(x / tpu, 2) for x in v])
    return rows


def main():
    # 다른 사람이 돌린 실행은 그 사람의 out/에만 있다. 이 컴퓨터의 out/로 p2_runs.csv를
    # 덮어쓰지 않도록, 묶음과 파일 이름을 고를 수 있게 한다.
    #   python3 collect_results.py --groups p2fp,p2pat --out p2_fp_patent_runs.csv
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--groups", default=",".join(GROUPS))
    ap.add_argument("--out", default="p2_runs.csv")
    a = ap.parse_args()
    groups = a.groups.split(",")
    runs, rounds = [], []
    dirs = sorted(d for g in groups for d in glob.glob(os.path.join(OUT, g + "_*"))
                  if os.path.isdir(d) and "_hang" not in d and "stuck" not in d
                  and "_killed" not in d
                  # nxp_estimate.py가 만든 추정(gem5 실행 아님)은 넣지 않는다
                  and os.path.exists(os.path.join(d, "gem5_stdout.log")))
    for d in dirs:
        name = os.path.basename(d)
        args = cmdline(d)
        if not args:
            continue
        cores = int(opt(args, "--cores"))
        st, sim = stats(d)
        row = {
            "name": name, "group": name.split("_")[0],
            "benchmark": opt(args, "--benchmark"), "cores": cores,
            "width": opt(args, "--width"), "gem5": "gem5_p2" if "gem5_p2" in args[0] else "gem5",
            "disk": os.path.basename(opt(args, "--disk", "")), "variant": variant(args),
            "detector_mode": opt(args, "--spin-detector", ""),
            "detect_throttle_cyc": opt(args, "--spin-detect-throttle", ""),
            "oracle_throttle_cyc": opt(args, "--spin-oracle-throttle", ""),
            "roi_max_ms": opt(args, "--roi-max-ms", ""),
            "wb_args": opt(args, "--wb-args", ""), "wb_spinmax": opt(args, "--wb-spinmax", ""),
            "wb_point": (WB_POINT.search(name + "_") or [None, ""])[1] if "wb" in name else "",
            "rep": (REP.search(name) or [None, ""])[1],
            "pinned": int("--pin-threads" in args),  # 스레드를 코어에 고정한 진단 실행
        }
        rj = os.path.join(d, "result.json")
        t = None
        if os.path.exists(rj):
            r = json.load(open(rj)); p = r["performance"]; P = r["power"]; T = r["temperature_C"]
            t = p["roi_seconds"]
            row.update(roi_ms=round(t * 1e3, 4), insts=p["committed_insts"], ipc=p["ipc"],
                       power_W=P["total_power_W"], dynamic_W=P["dynamic_power_W"],
                       leakage_W=P["leakage_power_W"], energy_J=round(P["total_power_W"] * t, 5),
                       peak_C=T["peak"], avg_C=T["average"])
        elif sim:
            row.update(roi_ms=round(sim * 1e3, 4))  # detect-only run (--roi-max-ms): no McPAT/HotSpot
        if st:
            sec = t or sim
            cyc = cores * sec * 3e9 if sec else 0
            row.update(sleep_pct=round(st.get("quiesceCycles", 0) / cyc * 100, 3) if cyc else "",
                       throttled_pct=round(st.get("spinThrottledCycles", 0) / cyc * 100, 3) if cyc else "",
                       spin_windows=int(st.get("spinWindows", 0)),
                       spin_det_windows=int(st.get("spinDetWindows", 0)))
        row["completed"] = int(os.path.exists(rj))
        runs.append(row)
        # 라운드별 기록은 ROI 뒤 KVM으로 계속 돌린 실행(stats_full.txt 있음)만 유효하다.
        # 그 전 실행(p2wb2)은 workend에서 끝나 WB 줄이 warm-up 실행의 것이다.
        if row["benchmark"] == "waitbench" and os.path.exists(os.path.join(d, "gem5", "stats_full.txt")):
            for rr in wb_rounds(d, t):
                rounds.append([name, row["variant"], row["wb_point"], row["rep"]] + rr)

    os.makedirs(RES, exist_ok=True)
    cols = ["name", "group", "benchmark", "cores", "width", "gem5", "disk", "variant",
            "detector_mode", "detect_throttle_cyc", "oracle_throttle_cyc", "roi_max_ms",
            "wb_args", "wb_spinmax", "wb_point", "rep", "completed", "roi_ms", "insts", "ipc",
            "power_W", "dynamic_W", "leakage_W", "energy_J", "peak_C", "avg_C",
            "sleep_pct", "throttled_pct", "spin_windows", "spin_det_windows", "pinned"]
    # 실행이 여러 컴퓨터에 나뉘어 있다. 이 컴퓨터의 out/에 없는 실행은 기존 줄을 그대로 둔다.
    here = {r["name"] for r in runs}
    runs_csv, rounds_csv = os.path.join(RES, a.out), os.path.join(RES, "wb_rounds.csv")
    if os.path.exists(runs_csv):
        runs += [r for r in csv.DictReader(open(runs_csv)) if r["name"] not in here]
        runs.sort(key=lambda r: r["name"])
    with open(runs_csv, "w", newline="") as f:
        w = csv.DictWriter(f, cols); w.writeheader(); w.writerows(runs)
    if not rounds:
        print(f"{len(runs)} runs -> {os.path.relpath(RES, PROJ)}/{a.out}")
        return
    if os.path.exists(rounds_csv):
        rounds += [r for r in list(csv.reader(open(rounds_csv)))[1:] if r[0] not in here]
        rounds.sort(key=lambda r: r[0])  # 안정 정렬이라 실행 안의 라운드 순서는 유지된다
    with open(rounds_csv, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["name", "variant", "wb_point", "rep", "round",
                    "skew_us", "wait_us", "exit_mean_us", "exit_max_us"])
        w.writerows(rounds)
    print(f"{len(runs)} runs, {len(rounds)} waitbench rounds -> {os.path.relpath(RES, PROJ)}/")


if __name__ == "__main__":
    main()
