"""특허(NXP US10963036B2)식 동작의 전력·온도 추정.

특허의 동작: 대기 루프를 찾으면 코어를 끄고(disabled mode), 감시하던 주소에 쓰기가 오거나
계산해 둔 반복 수(Niter)만큼의 시간이 지나면 깨운다. 깨울 때 건너뛴 반복만큼 레지스터와
메모리(카운터)를 "끄지 않았다면 됐을 값"으로 채운다(청구항 9). 그래서 실행 시간은 원래와 같고,
루프를 돌던 사이클만 꺼진다.

gem5에서 이 동작을 직접 흉내 내기는 어렵다(건너뛴 반복의 카운터 값을 써 넣어야 함). 그래서
mode 3 감지만 한 실행(시간 = baseline과 같은 실행)의 stats.txt를 고쳐서 McPAT/HotSpot을
다시 돌린다.
  - 코어 i: 감지된 루프에 있던 사이클(spinArmedCycles)을 busy -> idle(quiesce)로 옮긴다.
  - 그 코어의 다른 활동량(명령 수, ROB/IQ/regfile 접근 ...)은 같은 비율만큼 줄인다.
    (spin 루프의 사이클당 활동량이 그 코어의 평균과 같다고 가정)
  - L1 캐시와 L2, 버스 활동은 그대로 둔다 (spin 루프의 L1 hit를 빼지 않음 -> 절감을 적게 잡음).

사용: python3 nxp_estimate.py <감지만 한 실행 이름> <새 이름>
      그다음 run_whole_pipeline.py --skip-gem5 --name <새 이름> 으로 McPAT/HotSpot을 돌린다.
"""
import os
import re
import shutil
import sys

PROJ = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
src, dst = (os.path.join(PROJ, "out", n) for n in sys.argv[1:3])
os.makedirs(os.path.join(dst, "gem5"), exist_ok=True)
for f in ("config.json", "config.ini"):
    shutil.copy(os.path.join(src, "gem5", f), os.path.join(dst, "gem5", f))

lines = open(os.path.join(src, "gem5", "stats.txt")).read().splitlines(keepends=True)
LINE = re.compile(r"^(board\.processor\.switch(\d*)\.core\.)(\S+)(\s+)([-0-9.e+]+)(.*)$", re.S)

# 1) 코어별 busy / quiesce / 감지된 루프 사이클
cyc, qui, arm = {}, {}, {}
for l in lines:
    m = LINE.match(l)
    if not m:
        continue
    i, k, v = m.group(2), m.group(3), float(m.group(5))
    if k == "numCycles":
        cyc[i] = v
    elif k == "quiesceCycles":
        qui[i] = v
    elif k == "commit.spinArmedCycles":
        arm[i] = v
frac = {i: min(arm.get(i, 0) / cyc[i], 1.0) if cyc[i] else 0.0 for i in cyc}

# 2) 고친 stats.txt 쓰기 (ROI 덤프가 하나뿐이라고 가정)
out = []
for l in lines:
    m = LINE.match(l)
    if m and m.group(2) in frac:
        pre, i, k, sp, v, rest = m.groups()
        v = float(v)
        f = frac[i]
        if k == "numCycles":
            nv = cyc[i] - arm.get(i, 0)
        elif k == "quiesceCycles":
            nv = qui.get(i, 0) + arm.get(i, 0)
        elif "::" in k and k.split("::")[-1] in ("mean", "stdev", "gmean"):
            nv = v                                  # 분포의 평균값은 그대로
        elif re.search(r"(Rate|ipc|cpi|Ratio|rate|Percent)", k):
            nv = v
        else:
            nv = v * (1 - f)
        nv_s = str(int(round(nv))) if float(nv).is_integer() or "." not in m.group(5) else f"{nv:.6f}"
        out.append(f"{pre}{k}{sp}{nv_s}{rest}")
    else:
        out.append(l)
open(os.path.join(dst, "gem5", "stats.txt"), "w").writelines(out)

tot_c = sum(cyc.values())
print(f"{os.path.basename(dst)}: spin 사이클을 idle로 옮김 = "
      f"{sum(arm.values()) / 1e6:.1f}M / busy {tot_c / 1e6:.1f}M ({sum(arm.values()) / tot_c * 100:.1f}%)")
for i in sorted(frac, key=lambda x: int(x or 0)):
    print(f"  core{i or 0}: {frac[i] * 100:5.1f}%")
