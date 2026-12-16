"""특허(NXP)와 우리 제안의 비교 그래프. 사용: plot_patent.py [출력 폴더] [--old]
--old: 보완 전 특허 실행으로 모양만 시험 (그림에 TEST 표시)"""
import csv, json, os, re, sys
from collections import Counter
from statistics import mean
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager as fm
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
OLD = "--old" in sys.argv; a = [x for x in sys.argv[1:] if x != "--old"]
OUT = a[0] if a else f"{ROOT}/problem2/figures"; os.makedirs(OUT, exist_ok=True)
for f in ("malgun.ttf", "malgunbd.ttf"): fm.fontManager.addfont(f"/mnt/c/Windows/Fonts/{f}")
INK, MUTED, GRID = "#191919", "#666666", "#e6e6e6"
plt.rcParams.update({"font.family": "Malgun Gothic", "font.size": 9, "axes.unicode_minus": False, "text.color": INK,
    "axes.labelcolor": MUTED, "xtick.color": INK, "ytick.color": MUTED, "axes.edgecolor": "#bbbbbb",
    "axes.spines.top": False, "axes.spines.right": False, "axes.spines.left": False, "ytick.left": False, "xtick.bottom": False})
COL = {"Baseline": "#8c8c8c", "특허 (NXP)": "#f47230", "우리 제안": "#257de0"}

def out(n):
    r = json.load(open(f"{ROOT}/out/{n}/result.json")); t = r["performance"]["roi_seconds"]; w = r["power"]["total_power_W"]
    d = dict(t=t * 1e3, e=w * t, w=w, c=r["temperature_C"]["peak"])
    pg = f"{ROOT}/out/{n}/result_pg.json"
    if "patent" in n:                       # 특허는 꺼진 코어의 누설 절감까지 넣은 값
        p = json.load(open(pg)); d.update(e=p["energy_J"], w=p["power_W"], c=p["peak_C"])
    return d
def p1(b):
    return [dict(t=float(r["roi_ms"]), w=float(r["power_W"]), e=float(r["roi_ms"]) * float(r["power_W"]) / 1e3, c=float(r["peak_C"]))
            for r in csv.DictReader(open(f"{ROOT}/problem1/results/runs.csv"))
            if (r["benchmark"], r["cores"], r["width"], r["rob"], r["l2"], r["size"]) == (b, "8", "4", "128", "2MiB", "simsmall")]
def p2(*names):
    R = [r for f in ("p2_runs", "p2_fp_patent_runs") for r in csv.DictReader(open(f"{ROOT}/problem2/results/{f}.csv"))]
    return [dict(t=float(r["roi_ms"]), w=float(r["power_W"]), e=float(r["energy_J"]), c=float(r["peak_C"])) for r in R if r["name"] in names]
def runs(pre):
    return sorted(n for n in os.listdir(f"{ROOT}/out") if re.fullmatch(pre + r"_r\d", n) and os.path.exists(f"{ROOT}/out/{n}/result.json"))
PAT = "cmp_{}_patent" if OLD else "v2_{}_patent"
sc_pat, sc_our = runs(PAT.format("sc")), runs("cmp_sc_ours")
DATA = {"Baseline": p1("streamcluster") + p2("p2probe_sc_c8_t0_r1", "p2probe_sc_c8_t0_r2", "p2probe_sc_c8_t0_r3", "p2pat_sc_c8_det3_full", "p2pat_sc_c8_det3_full_r2"),
        "특허 (NXP)": [out(n) for n in sc_pat], "우리 제안": [out(n) for n in sc_our] + p2("p2chk_sc_c8_det2_t140_r1", "p2chk_sc_c8_det2_t140_r2")}

def save(fig, name):
    if OLD: fig.text(.5, .5, "TEST", fontsize=60, color="#ff0000", alpha=.2, ha="center", va="center")
    for e in ("png", "pdf"): fig.savefig(f"{OUT}/{name}.{e}", dpi=300, bbox_inches="tight", facecolor="white")
    plt.close(fig)
def grid(ax): ax.grid(axis="y", color=GRID, lw=.8); ax.set_axisbelow(True)

# 그림 1: streamcluster의 시간, 에너지, 평균 전력. 막대 = 평균, 점 = 실행 1회
fig, axs = plt.subplots(1, 3, figsize=(7.2, 2.7))
for ax, (k, ttl, f) in zip(axs, (("t", "실행 시간 (ms)", "{:.1f}"), ("e", "에너지 (J)", "{:.2f}"), ("w", "평균 전력 (W)", "{:.1f}"))):
    top = max(d[k] for v in DATA.values() for d in v)
    for i, (n, v) in enumerate(DATA.items()):
        y = [d[k] for d in v]; m = mean(y)
        ax.bar(i, m, .5, color=COL[n])
        xs = [i + (.16 * (2 * j / (len(y) - 1) - 1) if len(y) > 1 else 0) for j in range(len(y))]
        ax.scatter(xs, y, s=13, color=INK, edgecolor="white", lw=.7, zorder=3)
        ax.text(i, max(y + [m]) + top * .04, f.format(round(m, 3) + 1e-6), ha="center", va="bottom", fontweight="bold")
    ax.set_xticks(range(3), [f"{n}\n({len(v)}회)" for n, v in DATA.items()], fontsize=8)
    ax.set_title(ttl, loc="left", fontsize=10); ax.set_ylim(0, top * 1.17); grid(ax)
fig.tight_layout(w_pad=1.6); save(fig, "fig_patent_result")

# 그림 2: 8개 코어의 시간을 더해 어디에 썼는지 (실행 평균)
def core_time(n):
    s = Counter()
    for l in open(f"{ROOT}/out/{n}/gem5/stats.txt"):
        m = re.match(r"\S*switch\d*\.core\.(?:commit\.|fetch\.)?(numCycles|quiesceCycles|spinGatedCycles|spinThrottledCycles) +(\d+)", l)
        if m: s[m[1]] += int(m[2])
    g = s["spinGatedCycles"]; sl = s["quiesceCycles"] - g; w = g + s["spinThrottledCycles"]   # 꺼진 cycle은 quiesce에 포함됨
    return [x / 3e6 for x in (s["numCycles"] + s["quiesceCycles"] - sl - w, w, sl)]
rows = [("특허 (NXP)", sc_pat), ("우리 제안", sc_our + ["p2chk_sc_c8_det2_t140_r1", "p2chk_sc_c8_det2_t140_r2"])]
rows = [(n, [r for r in v if os.path.exists(f"{ROOT}/out/{r}/gem5/stats.txt")]) for n, v in rows]
fig, ax = plt.subplots(figsize=(7.2, 1.9)); PARTS = (("계산 등 나머지", "#b5b5b5", INK), ("감지된 spin (끄기 / 늦추기)", "#00b894", INK), ("sleep", "#f2a600", INK))
M = [[mean(c) for c in zip(*(core_time(r) for r in v))] for _, v in rows]; T = max(map(sum, M))
for i, m in enumerate(M):
    x = 0
    for (lab, c, tc), w in zip(PARTS, m):
        ax.barh(i, w, .5, left=x, color=c, edgecolor="white", lw=1.5, label=lab if i == 0 else None)
        if w > T * .05: ax.text(x + w / 2, i, f"{w:.0f}", ha="center", va="center", color=tc)
        x += w
    ax.text(x + T * .01, i, f"합계 {x:.0f}", va="center", fontweight="bold")
ax.set_yticks(range(2), [f"{n} ({len(v)}회)" for n, v in rows]); ax.invert_yaxis(); ax.set_xlim(0, T * 1.13)
ax.set_xlabel("8개 코어의 시간 합 (코어·ms)"); ax.grid(axis="x", color=GRID, lw=.8); ax.set_axisbelow(True)
ax.legend(loc="lower left", bbox_to_anchor=(0, 1), ncol=3, frameon=False, fontsize=8.5, handlelength=1, handleheight=1)
save(fig, "fig_patent_core_time")

# 그림 3: 나머지 벤치마크의 실행 시간 (Baseline 평균 = 1)
B = [("canneal", "canneal"), ("blackscholes", "bs"), ("freqmine", "fm")]
fig, ax = plt.subplots(figsize=(5.2, 2.5)); print("other benchmarks")
for i, (b, s) in enumerate(B):
    D = {"Baseline": p1(b), "특허 (NXP)": [out(n) for n in runs(PAT.format(s))], "우리 제안": [out(n) for n in runs(f"cmp_{s}_ours")]}
    base = mean(d["t"] for d in D["Baseline"])
    for j, (n, v) in enumerate(D.items()):
        if not v: continue
        y = [d["t"] / base for d in v]; x = i + (j - 1) * .26; m = mean(y)
        ax.bar(x, m, .24, color=COL[n], label=n if i == 0 else None)
        ax.scatter([x + (.06 * (2 * q / (len(y) - 1) - 1) if len(y) > 1 else 0) for q in range(len(y))], y, s=10, color=INK, edgecolor="white", lw=.6, zorder=3)
        ax.text(x, max(y) + .03, f"{m:.2f}", ha="center", fontsize=8)
        print(b, n, len(v), {k: round(mean(d[k] for d in v), 3) for k in "tewc"})
ax.set_xticks(range(3), [b for b, _ in B]); ax.set_ylim(0, 1.4); ax.set_title("실행 시간 (Baseline 평균 = 1)", loc="left", fontsize=10); grid(ax)
ax.legend(loc="lower left", bbox_to_anchor=(0, 1.1), ncol=3, frameon=False, fontsize=8.5, handlelength=1, handleheight=1)
save(fig, "fig_patent_others")
print("streamcluster")
for n, v in DATA.items(): print(n, len(v), {k: (round(mean(d[k] for d in v), 3), round(min(d[k] for d in v), 2), round(max(d[k] for d in v), 2)) for k in "tewc"})
for (n, v), m in zip(rows, M): print(n, len(v), [round(x) for x in m], "sleep %.1f%%" % (100 * m[2] / sum(m)))
