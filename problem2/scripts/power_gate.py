"""특허의 코어 끄기를 전원 차단(power gating)으로 볼 때의 전력과 온도.

gem5 결과는 그대로 두고 전력 단계만 다시 한다: McPAT을 power_gating=1로 다시 돌려 유닛마다
"끈 상태의 누설"을 얻고, 코어마다 실제로 꺼져 있던 cycle 비율만큼 그 값을 쓴다. 이후 HotSpot을 다시 돌린다.
기존 result.json(클록만 끄기)은 건드리지 않고 result_pg.json을 만든다.
사용: power_gate.py <run>...
"""
import json, os, re, sys
PROJ = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
sys.path[:0] = [f"{PROJ}/problem1/glue", f"{PROJ}/problem1/scripts"]
import glue_code2 as g2, run_whole_pipeline as pipe

def gated_frac(stats):
    v = {}
    for l in open(stats):
        m = re.match(r"board\.processor\.switch(\d*)\.core\.(numCycles|quiesceCycles|commit\.spinGatedCycles)\s+(\d+)", l)
        if m: v.setdefault(int(m[1] or 0), {}).setdefault(m[2].split(".")[-1], int(m[3]))
    return [v[i].get("spinGatedCycles", 0) / (v[i]["numCycles"] + v[i].get("quiesceCycles", 0)) for i in sorted(v)]

def run(name):
    out = f"{PROJ}/out/{name}"; d = f"{out}/pg"; os.makedirs(d, exist_ok=True)
    r = json.load(open(f"{out}/result.json"))
    frac = gated_frac(f"{out}/gem5/stats.txt")
    x = open(f"{out}/mcpat/mcpat_in.xml").read()
    x, n = re.subn(r'(<param name="power_gating" value=)"0"', r'\1"1"', x); assert n == 1
    open(f"{d}/in.xml", "w").write(x); pipe.run_mcpat(f"{d}/in.xml", f"{d}/mcpat_pg.txt")
    # 1) 켜진 상태 전력: 원래 McPAT 출력. 2) 끈 상태 누설: power gating 값을 일반 누설 자리에 넣어 같은 파서로 읽는다
    pg = re.sub(r"^(\s*)Subthreshold Leakage = .*\n\s*Subthreshold Leakage with power gating = ", r"\1Subthreshold Leakage = ",
                open(f"{d}/mcpat_pg.txt").read(), flags=re.M)
    open(f"{d}/mcpat_off.txt", "w").write(pg)
    on, n_cores, _ = g2.extract_blocks(g2.parse_mcpat(f"{out}/mcpat/mcpat_out.txt"))
    off, _, _ = g2.extract_blocks(g2.parse_mcpat(f"{d}/mcpat_off.txt"))
    assert len(frac) == n_cores, (len(frac), n_cores)
    P = {}
    for b, v in on.items():
        m = re.match(r"core(\d+)_", b); f = frac[int(m[1])] if m else 0.0
        P[b] = (v["dynamic"], (1 - f) * v["leakage"] + f * off[b]["leakage"])
    flp, _, _ = g2.make_floorplan(on, n_cores); names = [f[0] for f in flp]
    with open(f"{d}/chip.flp", "w") as f:
        for nm, w, h, x0, y0 in flp: f.write(f"{nm}\t{w:.9f}\t{h:.9f}\t{x0:.9f}\t{y0:.9f}\n")
    open(f"{d}/chip.ptrace", "w").write("\t".join(names) + "\n" + "\t".join(f"{sum(P[b]):.6f}" for b in names) + "\n")
    T = pipe.read_steady(pipe.run_hotspot(d), set(names))
    W = sum(map(sum, P.values())); t = r["performance"]["roi_seconds"]
    res = {"name": name, "roi_ms": t * 1e3, "gated_frac": frac, "power_W": W, "leakage_W": sum(p[1] for p in P.values()),
           "energy_J": W * t, "peak_C": max(T.values()), "clock_only_power_W": r["power"]["total_power_W"],
           "clock_only_energy_J": r["power"]["total_power_W"] * t, "clock_only_peak_C": r["temperature_C"]["peak"]}
    json.dump(res, open(f"{out}/result_pg.json", "w"), indent=2); return res

for n in sys.argv[1:]:
    r = run(n); print(n, *(f"{k}={r[k]:.3f}" for k in r if isinstance(r[k], float)))
