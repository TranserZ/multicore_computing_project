"""감지된 루프를 기계어로 분류: 루프 몸통(점프 목적지~back-edge)에 pause가 있으면 진짜 대기, 없으면 오탐.
사용: classify_detected.py <run>...   (커널: vmlinux, libgomp: LIBGOMP 환경변수로 준 .so)
streamcluster barrier(0x746, 0x7e0)는 이미 확인한 대기 루프라 따로 센다."""
import bisect, collections, os, re, subprocess, sys, functools
VM = "tools/resources/vmlinux-4.19.83"; GOMP = os.environ.get("LIBGOMP", "")
sy = sorted((int(p[0], 16), p[2]) for p in (l.split() for l in subprocess.run(["nm", VM], capture_output=True, text=True).stdout.splitlines()) if len(p) == 3 and p[1] in "tTwW")
A = [a for a, _ in sy]
def dis(f, a, b): return subprocess.run(["objdump", "-d", "--no-show-raw-insn", f"--start-address={a:#x}", f"--stop-address={b:#x}", f], capture_output=True, text=True).stdout
def body(f, pc):
    m = re.search(rf"^ *{pc:x}:\s+j\w+\s+(?:0x)?([0-9a-f]+)", dis(f, pc, pc + 8), re.M)
    return dis(f, int(m[1], 16), pc + 2) if m and int(m[1], 16) <= pc else None
@functools.lru_cache(None)
def cls(pc, sc):
    if pc < 1 << 47:
        if sc and pc & 0xfff in (0x746, 0x7e0): return "wait", "barrier"
        for c in (0x18858, 0x18f2f, 0x190d8, 0x19510):
            if GOMP and c & 0xfff == pc & 0xfff and "pause" in (body(GOMP, c) or ""): return "wait", f"libgomp+{c:#x}"
        return "?", f"user {pc:#x}"
    i = bisect.bisect_right(A, pc) - 1; b = body(VM, pc)
    return ("?" if b is None else "wait" if "pause" in b else "FP"), f"{sy[i][1]}+0x{pc - A[i]:x}"
for n in sys.argv[1:]:
    seen, d, c = set(), collections.Counter(), collections.defaultdict(lambda: [0, 0])
    for m in re.finditer(r"P2PC (\S+) (0x\w+) detections (\d+) backedges (\d+) cycles (\d+)", open(f"out/{n}/gem5_stdout.log", errors="replace").read()):
        if (m[1], m[2]) in seen: break
        seen.add((m[1], m[2])); k = cls(int(m[2], 16), "sc" in n)
        c[k][0] += int(m[3]); c[k][1] += int(m[5])
    st = collections.Counter()
    for l in open(f"out/{n}/gem5/stats.txt"):
        m = re.match(r"\S*switch\d*\.core\.(?:commit\.)?(numCycles|quiesceCycles|spinWindows) +(\d+)", l)
        if m: st[m[1]] += int(m[2])
    T = st["numCycles"] + st["quiesceCycles"]
    for t in ("wait", "FP", "?"):
        x = [v for k, v in c.items() if k[0] == t]
        print(f"{n:24s} {t:5s} det {sum(v[0] for v in x):7d} / win {st['spinWindows']:9d}  cycles {100*sum(v[1] for v in x)/T:.3f}%  ", *[f"{k[1]}:{v[0]}" for k, v in sorted(c.items(), key=lambda z: -z[1][1]) if k[0] == t][:9] if t != "wait" or "v" in os.environ else "")
