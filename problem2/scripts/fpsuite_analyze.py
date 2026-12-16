"""오탐 묶음(fpsuite) 정리 -> problem2/results/fp_suite.csv

커널마다: 감지 여부, 감지된 시간 비율(감지된 루프에서 보낸 cycle / 커널 cycle), 동작을 켰을 때의 시간 배수.
- 루프별 기록은 gem5가 stats dump 때 찍는 "P2PC <core> <pc> detections .. backedges .. cycles .." 줄을 쓴다.
  ROI 끝의 첫 dump만 쓴다(그 뒤 dump는 초기화 없이 누적되거나 ROI 밖이다).
- PC -> 커널은 게스트가 출력한 nm 주소로 매핑한다.
"""
import bisect, csv, os, re
PROJ = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
con = lambda r: open(f"{PROJ}/out/{r}/gem5/board.pc.com_1.device", errors="replace").read().replace("\r", "")

def times(r):
    d = {}
    for m in re.finditer(r"^FPS (\S+) cycles (\d+) value (\d+)", con(r), re.M):
        d[m[1]] = (int(m[2]), m[3])          # 마지막(측정) 실행 값이 남는다
    return d

def loops(r):
    t = con(r); t = t[t.find("FPB_NM_BEGIN"):t.find("FPB_NM_END")]
    sym = sorted((int(m[1], 16), m[2]) for m in re.finditer(r"^([0-9a-f]{16}) \w (.+)$", t, re.M))
    ad = [a for a, _ in sym]
    recs, seen = {}, set()
    for m in re.finditer(r"P2PC (\S+) (0x\w+) detections (\d+) backedges (\d+) cycles (\d+)",
                         open(f"{PROJ}/out/{r}/gem5_stdout.log", errors="replace").read()):
        pc = int(m[2], 16)
        if pc in seen: break                 # 두 번째 dump 시작
        seen.add(pc)
        if pc >= 1 << 47: name = "kernel"
        else:
            i = bisect.bisect_right(ad, pc) - 1
            name = re.sub(r"^unsigned long ", "", sym[i][1]).split("(")[0] if i >= 0 and pc < ad[-1] + 0x1000 else "other"
        e = recs.setdefault(name, [0, 0, 0])
        for j in range(3): e[j] += int(m[3 + j])
    return recs

if __name__ == "__main__":
    base = times("fps_base")
    det = {"wells": loops("fps_wells"), "ours": loops("fps_ours"), "patent": loops("fps_patent_act")}
    act = {"ours": times("fps_ours_act"), "patent": times("fps_patent_act")}
    rows = []
    for k, (c, v) in base.items():
        row = {"kernel": k, "base_cycles": c}
        for d, l in det.items():
            e = l.get(k, [0, 0, 0])
            row[f"{d}_detections"] = e[0]
            row[f"{d}_time_frac"] = round(min(e[2] / c, 1), 4)
        for d, t in act.items():
            row[f"{d}_slowdown"] = round(t[k][0] / c, 3)
            assert t[k][1] == v, (k, d)      # 계산 결과가 baseline과 같아야 한다
        rows.append(row)
    with open(f"{PROJ}/problem2/results/fp_suite.csv", "w", newline="") as f:
        w = csv.DictWriter(f, rows[0].keys()); w.writeheader(); w.writerows(rows)
    for r in rows: print(*r.values(), sep="\t")
    for d, l in det.items(): print(d, "매핑 안 됨:", {k: v for k, v in l.items() if k not in base})
