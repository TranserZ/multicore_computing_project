"""waitbench 라운드별 기록(WB 줄) 요약: python3 wbstat.py out/<run>...
 단위 µs. TSC→µs 변환은 KVM warm-up이 아닌 마지막(측정) 실행의 tsc_total / 3000 (3 GHz) 가정 후 ROI 시간과 비교 출력."""
import json, os, re, sys, statistics as st
for d in sys.argv[1:]:
    txt = open(os.path.join(d, 'gem5', 'board.pc.com_1.device'), errors='replace').read()
    runs = txt.split('WB tsc_total ')
    last = runs[-1]
    tsc_total = int(last.split()[0])
    rows = [tuple(map(float, m)) for m in re.findall(r'WB r \d+ skew (\d+) wait (\d+) exit_mean (\d+) exit_max (\d+)', last)]
    roi = json.load(open(os.path.join(d, 'result.json')))['performance']['roi_seconds'] * 1e6
    f = tsc_total / roi   # TSC ticks per µs (from ROI)
    wait = [r[1] / f for r in rows]; em = [r[2] / f for r in rows]; ex = [r[3] / f for r in rows]
    print(f"{os.path.basename(d):22s} tsc/us={f:7.1f} rounds={len(rows):3d} wait mean={st.mean(wait):8.1f} "
          f"exit_mean avg={st.mean(em):7.1f} p50={st.median(em):7.1f} max={max(em):8.1f}  exit_max avg={st.mean(ex):7.1f} max={max(ex):8.1f}")
