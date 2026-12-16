"""P2 확인 실험 요약: python3 summ.py out/<run> ...  (result.json + gem5 stats.txt)"""
import json, os, re, sys
for d in sys.argv[1:]:
    f = os.path.join(d, 'result.json')
    if not os.path.exists(f):
        print(d, '(no result)'); continue
    r = json.load(open(f)); p = r['performance']; P = r['power']
    t = p['roi_seconds']; w = P['total_power_W']
    st = {}
    for line in open(os.path.join(d, 'gem5', 'stats.txt')):
        m = re.match(r'(\S+)\s+([-0-9.e+]+)', line)
        if not m: continue
        k = m.group(1).rsplit('.', 1)[-1]
        if k in ('quiesceCycles', 'spinThrottledCycles', 'spinWindows', 'spinDetWindows', 'spinFalseBackEdges'):
            st[k] = st.get(k, 0) + float(m.group(2))
    cyc = 8 * t * 3e9
    print(f"{os.path.basename(d.rstrip('/')):30s} t={t*1e3:7.2f}ms insts={p['committed_insts']/1e6:7.0f}M "
          f"P={w:5.1f}W dyn={P['dynamic_power_W']:5.1f}W E={w*t:6.3f}J peak={r['temperature_C']['peak']:.2f}C "
          f"sleep={st.get('quiesceCycles',0)/cyc*100:5.1f}% thr={st.get('spinThrottledCycles',0)/cyc*100:4.1f}% "
          f"det={int(st.get('spinDetWindows',0))}/{int(st.get('spinWindows',0))}")
