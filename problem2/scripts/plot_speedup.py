"""반복 sweep의 평균 속도 향상 그래프 (x = 벤치마크, y = 속도 향상).

  python3 problem2/scripts/plot_speedup.py [--p1-csv out/p2_logs/p1_runs_main.csv]

속도 향상 = 기준선 ROI 평균 / I1 ROI 평균.
기준선은 노트북에서 새로 잰 base 실행이 있으면 그것, 없으면 Problem 1 기록(기본 구성)의 같은 조합.
결과 (problem2/results/figures/):
  speedup_c<코어>.png            코어 수마다 한 장, 벤치마크 안에 width 2·4·8 막대를 색으로 나눠 나란히
  speedup_w<width>.png           width마다 한 장, 벤치마크 안에 4코어·8코어 막대를 색으로 나눠 나란히
  speedup_c<코어>_w<width>.png   코어 x width 조합마다 한 장
  speedup_all.png                조합별 6장을 한 장에
  runs_c<코어>.png               실행 하나하나의 ROI를 점으로 (기준선과 I1 나란히), 묶음마다 실행 간 차이 ±%
  sc8_speedup.png                streamcluster 8코어: 기준선 대비 속도 향상 (ROI 중앙값 기준)
  sc8_stdev.png                  streamcluster 8코어: 실행 간 표준편차 (평균 대비 %, 괄호는 ms)
  speedup_desktop_c<코어>.png    speedup_c<코어>.png와 같되 기준선을 Problem 1 데스크톱 기록 우선 (없는 8코어 w2·w8은 노트북)
"""
import argparse, csv, os, statistics as st

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker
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
# 코어 수별 색: width 색과 겹치지 않게 같은 팔레트의 6·7번 칸 (색약 구분·흰 바탕 대비 3:1 모두 통과)
CORE_COLOR = {4: "#008a17", 8: "#6a4ce2"}
# 실행별 점 그래프: 기준선은 무채색(비교 기준), I1은 팔레트 1번 파랑
VARIANT = (("base", "기준선", "#8a8a8a"), ("i1", "I1 감지기", "#257de0"))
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
                data[(c, w, b)] = dict(speedup=st.mean(base) / st.mean(i1), n_i1=len(i1), n_base=len(base), src=src,
                                       i1=sorted(i1), base=sorted(base))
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


def draw_grouped(ax, data, series):
    """벤치마크마다 series의 막대를 나란히. series = [((코어, width), 색), ...]. 막대 사이는 바탕색 틈으로 나눈다."""
    style_axes(ax, 10)
    bw, step = (0.24, 0.26) if len(series) == 3 else (0.30, 0.32)
    for i, b in enumerate(BENCH):
        for k, ((c, w), color) in enumerate(series):
            d = data.get((c, w, b))
            x = i + (k - (len(series) - 1) / 2) * step
            if not d:
                ax.text(x, Y_MAX * 0.015, "기록\n없음", ha="center", va="bottom", color=TEXT2, fontsize=7, zorder=5)
                continue
            rounded_bar(ax, x, d["speedup"], bw, color=color)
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


def base_note_width(data, w):
    """width별 그래프의 기준선 출처 각주: 코어 수마다 어느 벤치마크가 어느 출처인지."""
    parts = []
    for src, label in (("노트북", "노트북에서 새로 잰 값"), ("데스크톱", "Problem 1 데스크톱 기록")):
        what, ns = [], set()
        for c in CORES:
            bs = [b for b in BENCH if (c, w, b) in data and data[(c, w, b)]["src"] == src]
            ns |= {data[(c, w, b)]["n_base"] for b in bs}
            if bs:
                what.append(f"{c}코어 " + ("전체" if bs == BENCH else "·".join(bs)))
        if what:
            ns = sorted(ns)
            n = f"{ns[0]}회" if len(ns) == 1 else f"{ns[0]}~{ns[-1]}회"
            parts.append(f"{', '.join(what)}는 {label}({n})")
    return "\n".join(f"기준선: {p}." for p in parts)


def i1_note(data, keep=lambda c, w: True, where="I1"):
    """부제: 속도 향상의 정의와, 그 그림에 들어간 칸들의 I1 실행 횟수."""
    ns = sorted({d["n_i1"] for (c, w, _), d in data.items() if keep(c, w)})
    n = f"각 {ns[0]}회" if len(ns) == 1 else f"{ns[0]}~{ns[-1]}회"
    return f"속도 향상 = 기준선 ROI 평균 ÷ I1 ROI 평균 ({where} {n})"


def grouped_figure(data, series, labels, title, note, foot, out):
    fig, ax = plt.subplots(figsize=(8.0, 4.6), dpi=200, facecolor=SURFACE)
    fig.subplots_adjust(left=0.08, right=0.98, top=0.78, bottom=0.18)
    draw_grouped(ax, data, series)
    ax.set_ylabel("속도 향상", color=TEXT2, fontsize=10)
    fig.text(0.08, 0.935, title, color=TEXT, fontsize=13, fontweight="bold", ha="left")
    fig.text(0.08, 0.885, note, color=TEXT2, fontsize=8.5, ha="left")
    handles = [Rectangle((0, 0), 1, 1, facecolor=color, edgecolor="none") for _, color in series]
    fig.legend(handles, labels, loc="upper left", bbox_to_anchor=(0.072, 0.875),
               ncol=len(series), frameon=False, fontsize=9, handlelength=1.0, handleheight=1.0, columnspacing=1.4,
               labelcolor=TEXT)
    fig.text(0.08, 0.02, foot, color=TEXT2, fontsize=7.5, ha="left", va="bottom", linespacing=1.5)
    fig.savefig(out, facecolor=SURFACE)
    plt.close(fig)
    print(os.path.relpath(out, PROJ))


def cv_pct(xs):
    """실행 간 차이: 표본 표준편차 ÷ 평균 (%)."""
    return st.stdev(xs) / st.mean(xs) * 100


def runs_figure(data, c, foot, out):
    """벤치마크마다 한 칸. width마다 기준선·I1 실행을 점으로 찍고, 평균(가로줄)과 실행 간 차이(±%)를 적는다."""
    fig, axes = plt.subplots(2, 2, figsize=(10, 7.4), dpi=200, facecolor=SURFACE)
    fig.subplots_adjust(left=0.07, right=0.985, top=0.83, bottom=0.11, hspace=0.38, wspace=0.16)
    off, spread = 0.19, 0.11
    for ax, b in zip(axes.flat, BENCH):
        cells = [data.get((c, w, b)) for w in WIDTHS]
        top = max(max(d["base"] + d["i1"]) for d in cells if d)
        ax.set_facecolor(SURFACE)
        ax.set_xlim(-0.6, len(WIDTHS) - 0.4)
        ax.set_ylim(0, top * 1.2)
        ax.yaxis.grid(True, color=GRID, linewidth=1, zorder=0)
        ax.set_axisbelow(True)
        for sp in ("top", "right", "left"):
            ax.spines[sp].set_visible(False)
        ax.spines["bottom"].set_color(AXIS)
        ax.tick_params(axis="y", length=0, colors=TEXT2, labelsize=9)
        ax.tick_params(axis="x", length=0, colors=TEXT, labelsize=10, pad=4)
        ax.yaxis.set_major_locator(matplotlib.ticker.MaxNLocator(5))
        ax.set_xticks(range(len(WIDTHS)))
        ax.set_xticklabels([f"width {w}" for w in WIDTHS])
        ax.set_title(b, loc="left", color=TEXT, fontsize=11, fontweight="bold", pad=8)
        for k, d in enumerate(cells):
            if not d:
                continue
            for (key, _, color), side in zip(VARIANT, (-1, 1)):
                xs, x0 = d[key], k + side * off
                n = len(xs)
                px = [x0 + ((j - (n - 1) / 2) / max(n - 1, 1)) * spread * 2 * min(1, (n - 1) / 3) for j in range(n)]
                ax.hlines(st.mean(xs), x0 - 0.15, x0 + 0.15, color=TEXT, linewidth=1.2, zorder=3)
                ax.scatter(px, xs, s=42, color=color, edgecolor=SURFACE, linewidth=1.2, zorder=4)
                ax.text(x0, max(xs) + top * 0.035, f"±{cv_pct(xs):.1f}%", ha="center", va="bottom",
                        color=TEXT, fontsize=8, zorder=5)
    for ax in axes[:, 0]:
        ax.set_ylabel("ROI (ms)", color=TEXT2, fontsize=10)
    fig.text(0.07, 0.955, f"{c}코어: 실행별 ROI와 실행 간 차이", color=TEXT, fontsize=13, fontweight="bold", ha="left")
    fig.text(0.07, 0.92, "점 하나 = 실행 1회 · 가로줄 = 평균 · ±% = 실행 간 차이(표준편차 ÷ 평균)",
             color=TEXT2, fontsize=9, ha="left")
    handles = [plt.Line2D([], [], marker="o", linestyle="", markersize=7, color=color) for _, _, color in VARIANT]
    fig.legend(handles, [name for _, name, _ in VARIANT], loc="upper left", bbox_to_anchor=(0.062, 0.915),
               ncol=2, frameon=False, fontsize=9.5, handletextpad=0.2, columnspacing=1.4, labelcolor=TEXT)
    fig.text(0.07, 0.015, foot, color=TEXT2, fontsize=7.5, ha="left", va="bottom", linespacing=1.5)
    fig.savefig(out, facecolor=SURFACE)
    plt.close(fig)
    print(os.path.relpath(out, PROJ))


def sc8_figure(data, kind, out):
    """보고서용: streamcluster 8코어에서 기준선과 감지기를 width마다 막대 두 개로 비교한다.
    kind = "speedup": 기준선 ROI 중앙값 ÷ 각 구성의 ROI 중앙값.
    kind = "stdev": 표본 표준편차 ÷ 평균 (%). 괄호는 ms 단위 표준편차."""
    cells = [data[(8, w, "streamcluster")] for w in WIDTHS]
    speed = kind == "speedup"
    ymax = 1.6 if speed else 50
    fig, ax = plt.subplots(figsize=(5.6, 4.2), dpi=200, facecolor=SURFACE)
    fig.subplots_adjust(left=0.115, right=0.98, top=0.76, bottom=0.17)
    ax.set_facecolor(SURFACE)
    ax.set_xlim(-0.55, len(WIDTHS) - 0.45)
    ax.set_ylim(0, ymax)
    fig.canvas.draw()
    ax.yaxis.grid(True, color=GRID, linewidth=1, zorder=0)
    ax.set_axisbelow(True)
    for sp in ("top", "right", "left"):
        ax.spines[sp].set_visible(False)
    ax.spines["bottom"].set_color(AXIS)
    ax.tick_params(axis="y", length=0, colors=TEXT2, labelsize=9.5)
    ax.tick_params(axis="x", length=0, colors=TEXT, labelsize=10.5, pad=5)
    ax.set_xticks(range(len(WIDTHS)))
    ax.set_xticklabels([f"width {w}" for w in WIDTHS])
    if speed:
        ax.set_yticks([0, 0.5, 1.0, 1.5])
        ax.set_yticklabels(["0", "0.5×", "1.0×", "1.5×"])
    else:
        ax.set_yticks([0, 10, 20, 30, 40, 50])
        ax.set_yticklabels(["0", "10%", "20%", "30%", "40%", "50%"])
    for k, d in enumerate(cells):
        for (key, _, color), side in zip(VARIANT, (-1, 1)):
            xs, x = d[key], k + side * 0.185
            if speed:
                ref = st.median(d["base"])
                h = ref / st.median(xs)
                rounded_bar(ax, x, h, 0.34, color=color)
                ax.text(x, h + ymax * 0.02, f"{h:.2f}×", ha="center", va="bottom", color=TEXT,
                        fontsize=10.5, fontweight="bold" if key == "i1" else "normal", zorder=6)
            else:
                h = cv_pct(xs)
                rounded_bar(ax, x, h, 0.34, color=color)
                ax.text(x, h + ymax * 0.02, f"{h:.1f}%", ha="center", va="bottom", color=TEXT, fontsize=10.5,
                        bbox=dict(facecolor=SURFACE, edgecolor="none", pad=0.8),
                        fontweight="bold" if key == "i1" else "normal", zorder=6)
                ax.text(x, h + ymax * 0.085, f"({st.stdev(xs):.1f} ms)", ha="center", va="bottom", color=TEXT2,
                        fontsize=8, zorder=6, bbox=dict(facecolor=SURFACE, edgecolor="none", pad=0.8))
    nb, ni = [len(d["base"]) for d in cells], {len(d["i1"]) for d in cells}
    runs = f"실행 수: 기준선 {'·'.join(map(str, nb))}회 (w2·w4·w8), 감지기 각 {'·'.join(map(str, sorted(ni)))}회"
    if speed:
        ax.set_ylabel("기준선 대비 속도", color=TEXT2, fontsize=10)
        title, note = "streamcluster 8코어: 기준선 대비 속도 향상", "기준선 ROI 시간 ÷ 각 구성의 ROI 시간 (여러 실행의 중앙값) · 높을수록 빠름"
    else:
        ax.set_ylabel("표준편차 ÷ 평균", color=TEXT2, fontsize=10)
        title, note = "streamcluster 8코어: 실행 간 표준편차", "ROI 시간의 표준편차를 평균으로 나눈 값 · 낮을수록 안정적"
    fig.text(0.03, 0.94, title, color=TEXT, fontsize=12.5, fontweight="bold", ha="left")
    fig.text(0.03, 0.888, note, color=TEXT2, fontsize=8.5, ha="left")
    handles = [Rectangle((0, 0), 1, 1, facecolor=color, edgecolor="none") for _, _, color in VARIANT]
    fig.legend(handles, ["기준선", "제안한 감지기"], loc="upper left", bbox_to_anchor=(0.02, 0.875), ncol=2,
               frameon=False, fontsize=9.5, handlelength=1.0, handleheight=1.0, columnspacing=1.4, labelcolor=TEXT)
    fig.text(0.03, 0.025, runs, color=TEXT2, fontsize=8, ha="left", va="bottom")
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

    for c in CORES:
        for w in WIDTHS:
            fig, ax = plt.subplots(figsize=(6.4, 4.0), dpi=200, facecolor=SURFACE)
            fig.subplots_adjust(left=0.10, right=0.97, top=0.82, bottom=0.17)
            draw(ax, data, c, w, title=False)
            ax.set_ylabel("속도 향상", color=TEXT2, fontsize=10)
            fig.text(0.10, 0.93, f"{c}코어 · width {w}", color=TEXT, fontsize=13, fontweight="bold", ha="left")
            fig.text(0.10, 0.875, i1_note(data, lambda cc, ww: (cc, ww) == (c, w)), color=TEXT2, fontsize=8.5, ha="left")
            out = os.path.join(FIG_DIR, f"speedup_c{c}_w{w}.png")
            fig.savefig(out, facecolor=SURFACE)
            plt.close(fig)
            print(os.path.relpath(out, PROJ))

    w_labels = [f"width {w}" for w in WIDTHS]
    by_width = lambda c: [((c, w), WIDTH_COLOR[w]) for w in WIDTHS]
    for c in CORES:
        grouped_figure(data, by_width(c), w_labels, f"{c}코어: width별 평균 속도 향상",
                       i1_note(data, lambda cc, ww: cc == c), base_note(data, c),
                       os.path.join(FIG_DIR, f"speedup_c{c}.png"))

    for w in WIDTHS:
        grouped_figure(data, [((c, w), CORE_COLOR[c]) for c in CORES], [f"{c}코어" for c in CORES],
                       f"width {w}: 코어 수별 평균 속도 향상", i1_note(data, lambda cc, ww: ww == w),
                       base_note_width(data, w),
                       os.path.join(FIG_DIR, f"speedup_w{w}.png"))

    for c in CORES:
        runs_figure(data, c, base_note(data, c), os.path.join(FIG_DIR, f"runs_c{c}.png"))

    for kind in ("speedup", "stdev"):
        sc8_figure(data, kind, os.path.join(FIG_DIR, f"sc8_{kind}.png"))

    desk = load(args.p1_csv, base_src="desktop")
    for c in CORES:
        foot = base_note(desk, c)
        missing = [w for w in WIDTHS if not any((c, w, b) in desk for b in BENCH)]
        if missing:
            foot += f"\n{c}코어 " + "·".join(f"w{w}" for w in missing) + "는 데스크톱 기준선 기록이 없어 비워 둠."
        title = f"{c}코어: width별 평균 속도 향상 (데스크톱 기준선 우선)"
        grouped_figure(desk, by_width(c), w_labels, title, i1_note(desk, lambda cc, ww: cc == c, "I1은 노트북"), foot,
                       os.path.join(FIG_DIR, f"speedup_desktop_c{c}.png"))

    fig, axes = plt.subplots(len(CORES), len(WIDTHS), figsize=(13, 7.6), dpi=200, facecolor=SURFACE)
    fig.subplots_adjust(left=0.05, right=0.99, top=0.85, bottom=0.09, hspace=0.45, wspace=0.12)
    for r, c in enumerate(CORES):
        for k, w in enumerate(WIDTHS):
            draw(axes[r][k], data, c, w, small=True)
    fig.text(0.05, 0.965, "I1(카운터 허용 감지기 + fetch 늦추기)의 평균 속도 향상", color=TEXT,
             fontsize=13, fontweight="bold", ha="left")
    fig.text(0.05, 0.932, i1_note(data), color=TEXT2, fontsize=9.5, ha="left")
    out = os.path.join(FIG_DIR, "speedup_all.png")
    fig.savefig(out, facecolor=SURFACE)
    plt.close(fig)
    print(os.path.relpath(out, PROJ))


if __name__ == "__main__":
    main()
