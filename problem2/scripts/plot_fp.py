"""오탐 그래프: 기다림이 없는 계산 60개 중 오탐 16개의 시간 배수 (우리 제안 / Baseline). 사용: plot_fp.py [출력 폴더]"""
import csv, math, os, sys
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager as fm
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
OUT = sys.argv[1] if len(sys.argv) > 1 else f"{ROOT}/problem2/figures"
fm.fontManager.addfont("/mnt/c/Windows/Fonts/malgun.ttf"); fm.fontManager.addfont("/mnt/c/Windows/Fonts/malgunbd.ttf")
INK, MUTED = "#191919", "#666666"
plt.rcParams.update({"font.family": "Malgun Gothic", "font.size": 9, "axes.unicode_minus": False, "text.color": INK})
R = [r for r in csv.DictReader(open(f"{ROOT}/problem2/results/fp_suite.csv")) if r["kernel"][0] == "k"]
assert len(R) == 60
fp = [r for r in R if int(r["ours_detections"]) > 0]; ok = [r for r in R if r not in fp]
g = lambda v: math.exp(sum(math.log(float(r["ours_slowdown"])) for r in v) / len(v))
for r in sorted(fp, key=lambda r: -float(r["ours_slowdown"])): print(r["kernel"], r["ours_slowdown"], "wells", r["wells_detections"], "frac", r["ours_time_frac"])
print(len(fp), g(fp), len(ok), g(ok), "정상 범위", min(float(r["ours_slowdown"]) for r in ok), max(float(r["ours_slowdown"]) for r in ok), "전체", g(R))
NAME = {"k07_popcount_O3": "1의\n개수", "k03_collatz_O3": "콜라츠\n수열", "k06_fib_O3": "피보\n나치", "k29_dot4_O3": "내적\n(4개)", "k19_sort6_O3": "정렬\n(6개)",
        "k17_matmul3_O3": "행렬 곱\n(3×3)", "k09_leibniz_O3": "원주율\n급수", "k30_modpow_O3": "모듈러\n거듭제곱", "k11_horner_O3": "다항식", "k10_mandelbrot_O3": "만델\n브로",
        "k01_lcg_O3": "난수\n(LCG)", "k02_xorshift_O3": "난수\n(xorshift)", "k05_prime_O3": "소수\n판정", "k04_gcd_O3": "최대\n공약수", "k08_isqrt_O3": "제곱근", "k05_prime_O0": "소수\n(-O0)"}
fp.sort(key=lambda r: -float(r["ours_slowdown"])); V = [float(r["ours_slowdown"]) for r in fp]
lo, hi = min(float(r["ours_slowdown"]) for r in ok), max(float(r["ours_slowdown"]) for r in ok)
fig, ax = plt.subplots(figsize=(7.2, 2.2))
ax.bar(range(16), V, .6, color="#257de0")
for i, v in enumerate(V): ax.text(i, v + .9, f"{v:.1f}", ha="center", fontsize=8.5)
ax.axhline(1, color=INK, lw=1, ls=(0, (3, 2))); ax.set_xlim(-.6, 15.6); ax.set_ylim(0, 55)
ax.text(15.6, 50, f"오탐 16개의 평균 {g(fp):.1f}배", ha="right", va="top", bbox=dict(fc="white", ec="none", pad=1.5), fontsize=10, fontweight="bold")
ax.text(15.6, 42.5, f"제대로 판정한 나머지 44개는 {lo:.2f}–{hi:.2f}배", ha="right", va="top", bbox=dict(fc="white", ec="none", pad=1.5), color=MUTED)
ax.text(15.6, 35.5, "점선 = Baseline (1배)", ha="right", va="top", bbox=dict(fc="white", ec="none", pad=1.5), color=MUTED)
ax.set_xticks(range(16), [NAME[r["kernel"]] for r in fp], fontsize=7); ax.set_yticks([0, 10, 20, 30, 40, 50])
ax.tick_params(length=0); ax.tick_params(axis="y", labelcolor=MUTED); ax.set_title("실행 시간 (Baseline 대비 배수)", loc="left", fontsize=10)
ax.grid(axis="y", color="#e6e6e6", lw=.8); ax.set_axisbelow(True)
for s in ("top", "right", "left"): ax.spines[s].set_visible(False)
ax.spines["bottom"].set_color("#bbbbbb")
for e in ("png", "pdf"): fig.savefig(f"{OUT}/fig_false_positive.{e}", dpi=300, bbox_inches="tight", facecolor="white")
