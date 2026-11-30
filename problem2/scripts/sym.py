"""커널 PC → 함수+오프셋: python3 sym.py <vmlinux> <pc>..."""
import bisect, subprocess, sys
syms = []
for l in subprocess.run(['nm', '-n', sys.argv[1]], capture_output=True, text=True).stdout.splitlines():
    p = l.split()
    if len(p) == 3 and p[1] in 'tTwW':
        syms.append((int(p[0], 16), p[2]))
addrs = [a for a, _ in syms]
for pc in sys.argv[2:]:
    v = int(pc, 16); i = bisect.bisect_right(addrs, v) - 1
    print(pc, f"{syms[i][1]}+0x{v - syms[i][0]:x}")
