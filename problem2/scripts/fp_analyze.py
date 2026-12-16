"""오탐 실험 정리.

  python3 problem2/scripts/fp_analyze.py micro     # fpbench: 커널(루프)별 감지 여부와 늦추기 손해
  python3 problem2/scripts/fp_analyze.py parsec    # PARSEC 짧은 실행: 감지된 PC를 함수 이름으로

fpbench
  - 감지 여부: gem5가 처음 감지한 루프마다 남기는 "flagged a non-barrier loop: back-edge pc" 줄을
    게스트에서 출력한 `nm` 주소 범위로 커널 함수에 매핑한다.
  - 손해: 각 커널의 TSC cycle을 baseline(원본 gem5)과 비교한다(늦추기 140 실행).
결과는 problem2/results/fp_micro.csv, fp_parsec_pcs.csv 로도 저장한다.
"""
import bisect
import csv
import glob
import os
import re
import subprocess
import sys

PROJ = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
OUT = os.path.join(PROJ, "out")
RES = os.path.join(PROJ, "problem2", "results")
VMLINUX = os.path.join(PROJ, "tools", "resources", "vmlinux-4.19.83")
FLAG = re.compile(r"flagged a non-barrier loop: back-edge pc (0x[0-9a-f]+)")
KERNELS = ["k1_reg_lcg", "k2_volatile_counter", "k3_o0_linear", "k4_o0_nonlinear",
           "k5_array", "k6_small_table", "k7_o0_sum_const", "w1_spin_reg", "w2_spin_volatile"]

_ksyms = None


def ksym(pc):
    global _ksyms
    if _ksyms is None:
        _ksyms = []
        nm = subprocess.run(["nm", "-n", VMLINUX], capture_output=True, text=True).stdout
        for l in nm.splitlines():
            p = l.split()
            if len(p) == 3 and p[1] in "tTwW":
                _ksyms.append((int(p[0], 16), p[2]))
    a = [x for x, _ in _ksyms]
    i = bisect.bisect_right(a, pc) - 1
    return f"{_ksyms[i][1]}+0x{pc - _ksyms[i][0]:x}"


def flagged(run):
    log = os.path.join(OUT, run, "gem5_stdout.log")
    if not os.path.exists(log):
        return None
    return sorted({int(m.group(1), 16) for m in FLAG.finditer(open(log, errors="replace").read())})


def console(run):
    p = os.path.join(OUT, run, "gem5", "board.pc.com_1.device")
    return open(p, errors="replace").read() if os.path.exists(p) else ""


def fpb_cycles(run):
    """측정 실행(두 번째 출력)의 커널별 TSC cycle"""
    c = console(run)
    vals = {}
    for m in re.finditer(r"FPB (\w+)\s+cycles (\d+)", c):
        vals[m.group(1)] = int(m.group(2))     # 마지막(측정) 실행 값이 남는다
    return vals


def fpb_ranges(run):
    c = console(run)
    s = c.find("FPB_NM_BEGIN"); e = c.find("FPB_NM_END")
    rng = []
    for l in c[s:e].splitlines():
        m = re.match(r"([0-9a-f]{16}) [Tt] (\w+)", l.strip())
        if m:
            rng.append((int(m.group(1), 16), m.group(2)))
    return sorted(rng)


def where(pc, rng):
    if pc >= 0xffff800000000000:
        return "kernel:" + ksym(pc)
    names = [n for a, n in rng if a <= pc]
    if rng and names and pc < rng[-1][0] + 0x400:
        return names[-1]
    return "user-other"


def micro():
    base = fpb_cycles("p2fp_base")
    rows = []
    for mode in (1, 2, 3, 4):
        det, thr = f"p2fp_det{mode}", f"p2fp_det{mode}_t140"
        pcs = flagged(det)
        if pcs is None:
            continue
        rng = fpb_ranges(det)
        loc = [where(p, rng) for p in pcs]
        tc = fpb_cycles(thr) if flagged(thr) is not None else {}
        for k in KERNELS:
            slow = tc.get(k, 0) / base[k] if base.get(k) and tc.get(k) else None
            rows.append({"mode": mode, "kernel": k, "flagged": int(k in loc),
                         "base_cycles": base.get(k), "t140_cycles": tc.get(k),
                         "slowdown_t140": round(slow, 3) if slow else None})
        others = sorted({l for l in loc if l not in KERNELS})
        print(f"mode {mode}: 커널 외에 감지된 곳: {', '.join(others) or '-'}")
    print(f"\n{'kernel':22s}" + "".join(f"  m{m}:det slow" for m in (1, 2, 3, 4)))
    for k in KERNELS:
        line = f"{k:22s}"
        for m in (1, 2, 3, 4):
            r = next((r for r in rows if r["mode"] == m and r["kernel"] == k), None)
            if r is None:
                line += "        -     "
                continue
            s = f"{r['slowdown_t140']:.2f}x" if r["slowdown_t140"] else "  -  "
            line += f"     {'O' if r['flagged'] else '.'} {s:>6s}"
        print(line)
    os.makedirs(RES, exist_ok=True)
    with open(os.path.join(RES, "fp_micro.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader(); w.writerows(rows)


def parsec():
    rows = []
    for d in sorted(glob.glob(os.path.join(OUT, "p2*_c8_det*"))):
        run = os.path.basename(d)
        if not re.search(r"_det\d(_count)?$", run):
            continue
        pcs = flagged(run)
        if not pcs:
            continue
        st = {}
        sp = os.path.join(d, "gem5", "stats.txt")
        if os.path.exists(sp):
            for l in open(sp):
                m = re.match(r"\S+\.commit\.(spin\w+)\s+([-0-9.e+]+)", l)
                if m:
                    st[m.group(1)] = st.get(m.group(1), 0) + float(m.group(2))
        print(f"\n{run}: 감지된 루프 {len(pcs)}개, barrier 밖 back-edge {int(st.get('spinFalseBackEdges', 0))}"
              f" (user {int(st.get('spinFalseUserBackEdges', 0))}), oracle 재현 "
              f"{st.get('spinOracleCovered', 0) / st['spinOracleBackEdges'] * 100 if st.get('spinOracleBackEdges') else 0:.2f}%")
        for p in pcs:
            name = ksym(p) if p >= 0xffff800000000000 else "user (libc/ld.so 등)"
            print(f"   {p:#x}  {name}")
            rows.append({"run": run, "pc": hex(p), "where": name})
    os.makedirs(RES, exist_ok=True)
    with open(os.path.join(RES, "fp_parsec_pcs.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["run", "pc", "where"])
        w.writeheader(); w.writerows(rows)


if __name__ == "__main__":
    {"micro": micro, "parsec": parsec}[sys.argv[1] if len(sys.argv) > 1 else "micro"]()
