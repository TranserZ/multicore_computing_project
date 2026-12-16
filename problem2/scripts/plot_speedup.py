"""기준선과 제안한 감지기(I1)의 속도 비교 그래프. 코어 수마다 한 장.

  python3 problem2/scripts/plot_speedup.py [--p1-csv out/p2_logs/p1_runs_main.csv]

결과: problem2/results/figures/c1_all.png, c4_all.png, c8_all.png
  - 벤치마크 4개 x width 3개마다 기준선·감지기 막대. 세 그림의 축 범위는 같다.
  - 높이 = 기준선 ROI 평균 / 각 구성의 ROI 평균, 에러 바 = ±표준편차.
쓰는 실행: 노트북 sweep(p2_runs.csv) + 예전에 다시 돌리며 뺐던 실행(p2_set_aside.csv)
  + Problem 1 데스크톱 기준선(기본 구성, warm-up 1회). 데스크톱에서는 감지기를 돌린 적이 없다.
이상치: 같은 칸(코어, width, 벤치마크, 구성)의 중앙값에서 30% 넘게 벗어난 실행은 양쪽 모두 뺀다.
  기준을 20~30% 사이에서 바꿔도 모든 칸의 속도 차이는 0.01 이내다.
"""
import argparse, csv, os, statistics as st

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.patches import FancyBboxPatch, Rectangle

PROJ = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
FIG_DIR = os.path.join(PROJ, "problem2", "results", "figures")
BENCH = ["blackscholes", "canneal", "freqmine", "streamcluster"]
WIDTHS = [2, 4, 8]
P1_DEFAULT = ("128", "64", "32", "32", "2MiB", "simsmall")  # rob, iq, lq, sq, l2, size

SURFACE, TEXT, TEXT2, GRID, AXIS = "#ffffff", "#191919", "#666666", "#e6e6e6", "#b3b3b3"
# 기준선은 무채색(비교 기준), 감지기는 파랑
OUTLIER = 0.30  # 중앙값에서 이 비율보다 멀면 이상치
VARIANT = (("base", "기준선", "#8a8a8a"), ("i1", "제안한 감지기", "#257de0"))
Y_MAX = 1.6  # 세 그림에 같은 y 범위를 써서 서로 비교할 수 있게 한다


def set_font():
    for f in ("NotoSansKR-Regular.ttf", "NotoSansKR-Bold.ttf"):
        p = os.path.join("/mnt/c/Windows/Fonts", f)
        if os.path.exists(p):
            font_manager.fontManager.addfont(p)
    names = {f.name for f in font_manager.fontManager.ttflist}
    for name in ("Noto Sans KR", "Malgun Gothic", "Noto Sans CJK KR"):
        if name in names:
            plt.rcParams["font.family"] = name
            break
    plt.rcParams["axes.unicode_minus"] = False


def load(p1_csv, c):
    """(width, 벤치마크) -> 이상치를 뺀 실행별 ROI(ms)와 뺀 개수. c = 코어 수."""
    res = os.path.join(PROJ, "problem2", "results")
    rows = [(r["benchmark"], r["cores"], r["width"], "i1" if r["variant"] == "proposed_i1" else "base", r["roi_ms"])
            for r in csv.DictReader(open(os.path.join(res, "p2_runs.csv")))
            if r["group"] == "p2sweep" and r["completed"] == "1"]
    rows += [(r["benchmark"], r["cores"], r["width"], r["variant"], r["roi_ms"])
             for r in csv.DictReader(open(os.path.join(res, "p2_set_aside.csv")))]
    rows += [(r["benchmark"], r["cores"], r["width"], "base", r["roi_ms"]) for r in csv.DictReader(open(p1_csv))
             if (r["rob"], r["iq"], r["lq"], r["sq"], r["l2"], r["size"]) == P1_DEFAULT and r["warmup_runs"] == "1"]
    data = {}
    for w in WIDTHS:
        for b in BENCH:
            cell = data[(w, b)] = {"dropped": {}}
            for key in ("base", "i1"):
                xs = [float(x[4]) for x in rows if x[:4] == (b, str(c), str(w), key)]
                mid = st.median(xs)
                cell[key] = [x for x in xs if abs(x / mid - 1) <= OUTLIER]
                cell["dropped"][key] = sorted(x for x in xs if abs(x / mid - 1) > OUTLIER)
    return data


def count_note(data):
    """각주: 그림에 들어간 실행 수 (기준선/감지기)."""
    span = lambda ns: f"{min(ns)}" if min(ns) == max(ns) else f"{min(ns)}~{max(ns)}"
    return "실행 수(기준선/감지기): " + ", ".join(
        f"{b} " + "/".join(span([len(data[(w, b)][k]) for w in WIDTHS]) for k in ("base", "i1")) + "회" for b in BENCH)


def rounded_bar(ax, x, h, width, r_px=4, color="#257de0"):
    """끝(위)만 4px 둥글고 기준선 쪽은 각진 막대."""
    fig = ax.figure
    bbox = ax.get_window_extent()
    x0, x1 = ax.get_xlim()
    y0, y1 = ax.get_ylim()
    rx = r_px * (x1 - x0) / bbox.width
    ry = r_px * (y1 - y0) / bbox.height
    left = x - width / 2
    if h <= 2 * ry:
        ax.add_patch(Rectangle((left, 0), width, h, facecolor=color, edgecolor="none", zorder=3))
        return
    ax.add_patch(FancyBboxPatch((left, 0), width, h, boxstyle=f"round,pad=0,rounding_size={rx}",
                                mutation_aspect=ry / rx, facecolor=color, edgecolor="none", zorder=3))
    ax.add_patch(Rectangle((left, 0), width, h - ry, facecolor=color, edgecolor="none", zorder=3))


def all_bench_figure(data, c, foot, out):
    """한 코어 수의 결과를 그래프 하나에: 벤치마크 4개 x width 3개마다 기준선·감지기 막대.
    높이 = 기준선 ROI 평균 ÷ 각 구성의 ROI 평균, 에러 바 = ±(표본 표준편차 ÷ 평균) x 높이. 1회뿐이면 에러 바가 없다."""
    ymax, pair, gap = Y_MAX, 1.0, 0.55  # pair: width 한 쌍의 간격, gap: 벤치마크 사이에 더 두는 간격
    fig, ax = plt.subplots(figsize=(9.2, 4.3), dpi=200, facecolor=SURFACE)
    fig.subplots_adjust(left=0.085, right=0.99, top=0.77, bottom=0.235)
    group = len(WIDTHS) * pair + gap
    ax.set_facecolor(SURFACE)
    ax.set_xlim(-0.5 * pair - gap / 2, len(BENCH) * group - 0.5 * pair - gap / 2)
    ax.set_ylim(0, ymax)
    fig.canvas.draw()
    ax.yaxis.grid(True, color=GRID, linewidth=1, zorder=0)
    ax.set_axisbelow(True)
    for sp in ("top", "right", "left"):
        ax.spines[sp].set_visible(False)
    ax.spines["bottom"].set_color(AXIS)
    ax.tick_params(axis="y", length=0, colors=TEXT2, labelsize=9.5)
    ax.tick_params(axis="x", length=0, colors=TEXT2, labelsize=9, pad=4)
    ax.set_yticks([0, 0.5, 1.0, 1.5])
    ax.set_yticklabels(["0", "0.5×", "1.0×", "1.5×"])
    ax.set_ylabel("기준선 대비 속도", color=TEXT2, fontsize=10)
    ticks = []
    for i, b in enumerate(BENCH):
        for k, w in enumerate(WIDTHS):
            d, x0 = data[(w, b)], i * group + k * pair
            ticks.append((x0, f"width {w}"))
            for (key, _, color), side in zip(VARIANT, (-1, 1)):
                xs, x = d[key], x0 + side * 0.205
                h = st.mean(d["base"]) / st.mean(xs)
                err = h * st.stdev(xs) / st.mean(xs) if len(xs) > 1 else 0
                rounded_bar(ax, x, h, 0.38, color=color)
                if err:
                    ax.errorbar(x, h, yerr=err, fmt="none", ecolor=TEXT, elinewidth=1.1, capsize=2.6, capthick=1.1, zorder=5)
                if key == "i1":  # 기준선은 정의상 1.00이라 감지기 값만 적는다
                    ax.text(x, h + err + ymax * 0.02, f"{h:.2f}", ha="center", va="bottom", color=TEXT, fontsize=9,
                            fontweight="bold", zorder=6,
                            bbox=dict(facecolor=SURFACE, edgecolor="none", pad=0.6) if h > 1.2 else None)  # 1.5× 격자선 위에서도 읽히게
        ax.annotate(b, xy=(i * group + pair * (len(WIDTHS) - 1) / 2, 0), xycoords=("data", "axes fraction"),
                    xytext=(0, -22), textcoords="offset points", ha="center", va="top", color=TEXT, fontsize=11,
                    fontweight="bold")
    ax.set_xticks([x for x, _ in ticks])
    ax.set_xticklabels([s for _, s in ticks])
    fig.text(0.015, 0.94, f"{c}코어: 기준선 대비 속도", color=TEXT, fontsize=13, fontweight="bold", ha="left")
    fig.text(0.015, 0.89, "기준선 ROI 시간 ÷ 각 구성의 ROI 시간 (평균) · 에러 바 = ±표준편차 · 중앙값에서 30% 넘게 벗어난 실행 제외",
             color=TEXT2, fontsize=8.8, ha="left")
    handles = [Rectangle((0, 0), 1, 1, facecolor=color, edgecolor="none") for _, _, color in VARIANT]
    fig.legend(handles, ["기준선 (= 1.00)", "제안한 감지기"], loc="upper left", bbox_to_anchor=(0.008, 0.88), ncol=2,
               frameon=False, fontsize=9.5, handlelength=1.0, handleheight=1.0, columnspacing=1.4, labelcolor=TEXT)
    fig.text(0.015, 0.02, foot, color=TEXT2, fontsize=7.8, ha="left", va="bottom", linespacing=1.5)
    fig.savefig(out, facecolor=SURFACE)
    plt.close(fig)
    print(os.path.relpath(out, PROJ))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--p1-csv", default=os.path.join(PROJ, "out", "p2_logs", "p1_runs_main.csv"))
    args = ap.parse_args()
    set_font()
    os.makedirs(FIG_DIR, exist_ok=True)
    for c in (1, 4, 8):
        data = load(args.p1_csv, c)
        all_bench_figure(data, c, count_note(data), os.path.join(FIG_DIR, f"c{c}_all.png"))
        for (w, b), d in data.items():
            for key, xs in d["dropped"].items():
                if xs:
                    print(f"  제외: {b} w{w} {key} {', '.join(f'{x:.1f}' for x in xs)} ms "
                          f"({len(xs)}/{len(xs) + len(d[key])}회)")


if __name__ == "__main__":
    main()
