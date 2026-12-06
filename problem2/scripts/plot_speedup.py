"""반복 sweep의 평균 속도 향상 그래프 (x = 벤치마크, y = 속도 향상).

  python3 problem2/scripts/plot_speedup.py [--p1-csv out/p2_logs/p1_runs_main.csv]

속도 향상 = 기준선 ROI 평균 / I1 ROI 평균.
기준선은 노트북에서 새로 잰 base 실행이 있으면 그것, 없으면 Problem 1 기록(기본 구성)의 같은 조합.
결과 (problem2/results/figures/):
  speedup_c<코어>.png            코어 수마다 한 장, 벤치마크 안에 width 2·4·8 막대를 색으로 나눠 나란히
  speedup_c<코어>_w<width>.png   코어 x width 조합마다 한 장
  speedup_all.png                조합별 6장을 한 장에
  speedup_desktop_c<코어>.png    speedup_c<코어>.png와 같되 기준선을 Problem 1 데스크톱 기록 우선 (없는 8코어 w2·w8은 노트북)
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
CORES, WIDTHS = [4, 8], [2, 4, 8]
P1_DEFAULT = ("128", "64", "32", "32", "2MiB", "simsmall")  # rob, iq, lq, sq, l2, size

SURFACE, TEXT, TEXT2, GRID, AXIS, BAR = "#ffffff", "#191919", "#666666", "#e6e6e6", "#b3b3b3", "#257de0"
# width별 색: 기본 범주 팔레트의 앞 3칸 (색약 구분 검사 통과). 주황·청록은 흰 바탕 대비가 3:1 미만이라 막대마다 값을 적는다.
WIDTH_COLOR = {2: "#257de0", 4: "#f47230", 8: "#00b894"}
Y_MAX = 3.6  # 모든 그래프에 같은 y 범위를 써서 서로 비교할 수 있게 한다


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


def load(p1_csv, base_src="auto"):
    """base_src: auto = 노트북 base 실행이 있으면 그것, 없으면 데스크톱 기록 / desktop = 반대로 데스크톱 기록 우선."""
    runs = [r for r in csv.DictReader(open(os.path.join(PROJ, "problem2", "results", "p2_runs.csv")))
            if r["group"] == "p2sweep" and r["completed"] == "1"]
    p1 = [r for r in csv.DictReader(open(p1_csv))
          if (r["rob"], r["iq"], r["lq"], r["sq"], r["l2"], r["size"]) == P1_DEFAULT]
    data = {}
    for c in CORES:
        for w in WIDTHS:
            for b in BENCH:
                same = [r for r in runs if r["benchmark"] == b and r["cores"] == str(c) and r["width"] == str(w)]
                i1 = [float(r["roi_ms"]) for r in same if "_i1" in r["name"]]
                lap = [float(r["roi_ms"]) for r in same if "_base" in r["name"]]
                desk = [float(r["roi_ms"]) for r in p1
                        if r["benchmark"] == b and r["cores"] == str(c) and r["width"] == str(w)]
                if base_src == "auto":
                    base, src = (lap, "노트북") if lap else (desk, "데스크톱")
                else:
                    base, src = (desk, "데스크톱") if desk else (lap, "노트북")
                if not i1 or not base:
                    continue
                data[(c, w, b)] = dict(speedup=st.mean(base) / st.mean(i1), n_i1=len(i1), n_base=len(base), src=src)
    return data


def rounded_bar(ax, x, h, width, r_px=4, color=BAR):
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


def style_axes(ax, fs):
    ax.set_facecolor(SURFACE)
    ax.set_xlim(-0.6, len(BENCH) - 0.05)  # 오른쪽 여백에 "기준선" 글자를 둔다
    ax.set_ylim(0, Y_MAX)
    ax.figure.canvas.draw()  # 축 크기를 확정해야 둥근 끝의 반지름을 픽셀로 맞출 수 있다
    ax.yaxis.grid(True, color=GRID, linewidth=1, zorder=0)
    ax.set_axisbelow(True)
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.spines["bottom"].set_color(AXIS)
    ax.tick_params(axis="y", length=0, colors=TEXT2, labelsize=fs)
    ax.tick_params(axis="x", length=0, colors=TEXT, labelsize=fs, pad=4)
    ax.set_yticks([0, 1, 2, 3])
    ax.set_yticklabels(["0", "1.0×", "2.0×", "3.0×"])
    ax.axhline(1.0, color=TEXT2, linewidth=1, zorder=4)
    ax.text(len(BENCH) - 0.07, 1.0 + Y_MAX * 0.01, "기준선", color=TEXT2, fontsize=fs - 1, ha="right", va="bottom", zorder=5)
    ax.set_xticks(range(len(BENCH)))
    ax.set_xticklabels(BENCH)


def draw(ax, data, c, w, small=False, title=True):
    fs = 8 if small else 10
    style_axes(ax, fs)
    bw = 0.42 if small else 0.38
    for i, b in enumerate(BENCH):
        d = data.get((c, w, b))
        if not d:
            continue
        rounded_bar(ax, i, d["speedup"], bw)
        ax.text(i, d["speedup"] + Y_MAX * 0.02, f"{d['speedup']:.2f}×", ha="center", va="bottom",
                color=TEXT, fontsize=fs, fontweight="bold", zorder=5)
        ax.annotate(f"기준선 {d['src']} {d['n_base']}회", xy=(i, 0), xycoords=("data", "axes fraction"),
                    xytext=(0, -24 if not small else -20), textcoords="offset points",
                    ha="center", va="top", color=TEXT2, fontsize=fs - 2)
    if title:
        ax.set_title(f"{c}코어 · width {w}", loc="left", color=TEXT, fontsize=fs + 2, fontweight="bold", pad=8)


def draw_grouped(ax, data, c):
    """벤치마크마다 width 2·4·8 막대 3개. 막대 사이는 바탕색 틈으로 나눈다."""
    style_axes(ax, 10)
    bw, step = 0.24, 0.26
    for i, b in enumerate(BENCH):
        for k, w in enumerate(WIDTHS):
            d = data.get((c, w, b))
            x = i + (k - 1) * step
            if not d:
                ax.text(x, Y_MAX * 0.015, "기록\n없음", ha="center", va="bottom", color=TEXT2, fontsize=7, zorder=5)
                continue
            rounded_bar(ax, x, d["speedup"], bw, color=WIDTH_COLOR[w])
            ax.text(x, d["speedup"] + Y_MAX * 0.015, f"{d['speedup']:.2f}", ha="center", va="bottom",
                    color=TEXT, fontsize=8.5, zorder=5,
                    bbox=dict(facecolor=SURFACE, edgecolor="none", pad=0.6))  # 기준선 가로줄 위에서도 읽히게


def base_note(data, c):
    """기준선 출처 각주: 노트북 새 측정과 Problem 1 데스크톱 기록이 어느 조합인지."""
    parts = []
    for src, label in (("노트북", "노트북에서 새로 잰 값"), ("데스크톱", "Problem 1 데스크톱 기록")):
        items = [(b, w, d["n_base"]) for (cc, w, b), d in data.items() if cc == c and d["src"] == src]
        if not items:
            continue
        by_b = {}
        for b, w, _ in items:
            by_b.setdefault(b, []).append(w)
        groups = {}
        for b in BENCH:
            if b in by_b:
                groups.setdefault(tuple(sorted(by_b[b])), []).append(b)
        what = ", ".join(f"{'·'.join(bs)} " + ("전체" if list(ws) == WIDTHS else "·".join(f"w{w}" for w in ws))
                         for ws, bs in groups.items())
        ns = sorted({n for *_, n in items})
        n = f"{ns[0]}회" if len(ns) == 1 else f"{ns[0]}~{ns[-1]}회"
        parts.append(f"{what}는 {label}({n})")
    return "\n".join(f"기준선: {p}." for p in parts)


def grouped_figure(data, c, title, note, foot, out):
    fig, ax = plt.subplots(figsize=(8.0, 4.6), dpi=200, facecolor=SURFACE)
    fig.subplots_adjust(left=0.08, right=0.98, top=0.78, bottom=0.18)
    draw_grouped(ax, data, c)
    ax.set_ylabel("속도 향상", color=TEXT2, fontsize=10)
    fig.text(0.08, 0.935, title, color=TEXT, fontsize=13, fontweight="bold", ha="left")
    fig.text(0.08, 0.885, note, color=TEXT2, fontsize=8.5, ha="left")
    handles = [Rectangle((0, 0), 1, 1, facecolor=WIDTH_COLOR[w], edgecolor="none") for w in WIDTHS]
    fig.legend(handles, [f"width {w}" for w in WIDTHS], loc="upper left", bbox_to_anchor=(0.072, 0.875),
               ncol=3, frameon=False, fontsize=9, handlelength=1.0, handleheight=1.0, columnspacing=1.4,
               labelcolor=TEXT)
    fig.text(0.08, 0.02, foot, color=TEXT2, fontsize=7.5, ha="left", va="bottom", linespacing=1.5)
    fig.savefig(out, facecolor=SURFACE)
    plt.close(fig)
    print(os.path.relpath(out, PROJ))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--p1-csv", default=os.path.join(PROJ, "out", "p2_logs", "p1_runs_main.csv"))
    args = ap.parse_args()
    set_font()
    data = load(args.p1_csv)
    os.makedirs(FIG_DIR, exist_ok=True)
    note = "속도 향상 = 기준선 ROI 평균 ÷ I1 ROI 평균 (I1 각 3회)"

    for c in CORES:
        for w in WIDTHS:
            fig, ax = plt.subplots(figsize=(6.4, 4.0), dpi=200, facecolor=SURFACE)
            fig.subplots_adjust(left=0.10, right=0.97, top=0.82, bottom=0.17)
            draw(ax, data, c, w, title=False)
            ax.set_ylabel("속도 향상", color=TEXT2, fontsize=10)
            fig.text(0.10, 0.93, f"{c}코어 · width {w}", color=TEXT, fontsize=13, fontweight="bold", ha="left")
            fig.text(0.10, 0.875, note, color=TEXT2, fontsize=8.5, ha="left")
            out = os.path.join(FIG_DIR, f"speedup_c{c}_w{w}.png")
            fig.savefig(out, facecolor=SURFACE)
            plt.close(fig)
            print(os.path.relpath(out, PROJ))

    for c in CORES:
        grouped_figure(data, c, f"{c}코어: width별 평균 속도 향상", note, base_note(data, c),
                       os.path.join(FIG_DIR, f"speedup_c{c}.png"))

    desk = load(args.p1_csv, base_src="desktop")
    desk_note = "속도 향상 = 기준선 ROI 평균 ÷ I1 ROI 평균 (I1은 노트북 각 3회)"
    for c in CORES:
        foot = base_note(desk, c)
        missing = [w for w in WIDTHS if not any((c, w, b) in desk for b in BENCH)]
        if missing:
            foot += f"\n{c}코어 " + "·".join(f"w{w}" for w in missing) + "는 데스크톱 기준선 기록이 없어 비워 둠."
        title = f"{c}코어: width별 평균 속도 향상 (데스크톱 기준선 우선)"
        grouped_figure(desk, c, title, desk_note, foot,
                       os.path.join(FIG_DIR, f"speedup_desktop_c{c}.png"))

    fig, axes = plt.subplots(len(CORES), len(WIDTHS), figsize=(13, 7.6), dpi=200, facecolor=SURFACE)
    fig.subplots_adjust(left=0.05, right=0.99, top=0.85, bottom=0.09, hspace=0.45, wspace=0.12)
    for r, c in enumerate(CORES):
        for k, w in enumerate(WIDTHS):
            draw(axes[r][k], data, c, w, small=True)
    fig.text(0.05, 0.965, "I1(카운터 허용 감지기 + fetch 늦추기)의 평균 속도 향상", color=TEXT,
             fontsize=13, fontweight="bold", ha="left")
    fig.text(0.05, 0.932, note, color=TEXT2, fontsize=9.5, ha="left")
    out = os.path.join(FIG_DIR, "speedup_all.png")
    fig.savefig(out, facecolor=SURFACE)
    plt.close(fig)
    print(os.path.relpath(out, PROJ))


if __name__ == "__main__":
    main()
