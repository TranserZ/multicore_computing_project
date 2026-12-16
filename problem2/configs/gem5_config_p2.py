"""
PARSEC 3.0 full-system run on X86 for the gem5 -> McPAT -> HotSpot flow.

Flow:
  1. Boot Linux and run everything before the ROI on KVM cores (fast).
     The benchmark is first run --warmup-runs times entirely on KVM so that
     its code/data pages are in memory; only the last run is measured.
  2. At the PARSEC ROI begin hook (m5 work_begin -> WORKBEGIN),
     switch to O3 cores and reset stats.
  3. At the ROI end hook (WORKEND), dump stats and stop.

So stats.txt contains the ROI only.

Example:
  gem5.opt -d out/bs_1c gem5_config.py --benchmark blackscholes --cores 1
"""

import argparse
import os
import time

import m5
from m5.objects import IQUnit

from gem5.components.boards.x86_board import X86Board
from gem5.components.cachehierarchies.classic.private_l1_shared_l2_walk_cache_hierarchy import (
    PrivateL1SharedL2WalkCacheHierarchy,
)
from gem5.components.memory import DualChannelDDR4_2400
from gem5.components.processors.cpu_types import CPUTypes
from gem5.components.processors.simple_switchable_processor import (
    SimpleSwitchableProcessor,
)
from gem5.isas import ISA
from gem5.resources.resource import DiskImageResource, KernelResource
from gem5.simulate.exit_event import ExitEvent
from gem5.simulate.simulator import Simulator
from gem5.utils.requires import requires

requires(isa_required=ISA.X86, kvm_required=True)

p = argparse.ArgumentParser()
p.add_argument(
    "--benchmark",
    required=True,
    choices=["blackscholes", "canneal", "freqmine", "streamcluster", "waitbench",
             "fpbench", "fpsuite"],
)
p.add_argument("--size", default="simsmall")
p.add_argument("--cores", type=int, default=1)
# Superscalar width: fetch/decode/rename/dispatch/issue/commit together.
# (writeback width is left at the gem5 default, see below.)
p.add_argument("--width", type=int, default=4)
p.add_argument("--rob", type=int, default=128)
p.add_argument("--iq", type=int, default=64)
p.add_argument("--lq", type=int, default=32)
p.add_argument("--sq", type=int, default=32)
p.add_argument("--clock", default="3GHz")
p.add_argument("--l1i", default="32KiB")
p.add_argument("--l1d", default="32KiB")
p.add_argument("--l2", default="2MiB")
# 디버그용: ROI 동안 이 간격(마이크로초)마다 통계를 따로 기록한다. 0이면 끔.
# 켜면 stats.txt에 블록이 여러 개 생기므로 파이프라인 결과용으로는 쓰지 않는다.
p.add_argument("--stat-period-us", type=int, default=0)
# 디버그용: ROI 시작부터 켤 gem5 debug flag (쉼표로 구분), ROI 시작 후 멈출 시간(ms)
p.add_argument("--roi-debug-flags", default="")
p.add_argument("--roi-max-ms", type=float, default=0)
# 측정 전에 KVM으로 같은 프로그램을 미리 실행하는 횟수.
# 필요한 코드/데이터 페이지를 메모리에 올려, ROI 안에서 디스크 I/O를 기다리지 않게 한다.
p.add_argument("--warmup-runs", type=int, default=1)
# P2 probe: oracle spin-loop fetch throttle (cycles per loop iteration, 0 = off)
p.add_argument("--spin-oracle-throttle", type=int, default=0)
# P2: window spin detector (0 off, 1 Wells SDB, 2 counter-tolerant) and its fetch stall
p.add_argument("--spin-detector", type=int, default=0)
p.add_argument("--spin-detect-throttle", type=int, default=0)
# P2: NXP 특허의 동작(코어 끄기 + 깨울 때 상태 맞추기). --spin-detector 3과 함께 쓴다.
p.add_argument("--spin-gate", type=int, default=0)
p.add_argument("--spin-gate-wake-latency", type=int, default=0)
p.add_argument("--spin-detect-window", type=int, default=1024)
p.add_argument("--spin-detect-threshold", type=int, default=8)
# P2 wait-length microbenchmark (--benchmark waitbench): "T R BASE EXTRA"
p.add_argument("--wb-args", default="8 10 50 200")
# spin limit compiled into the microbenchmark's parsec_barrier (35000 = PARSEC)
p.add_argument("--wb-spinmax", type=int, default=35000)
# 진단용: 스레드를 만든 순서대로 코어에 하나씩 고정한다 (bench/pin_threads.c를 게스트에서 빌드해 LD_PRELOAD)
p.add_argument("--pin-threads", action="store_true")
# P2 false-positive microbenchmark (--benchmark fpbench): iteration scale
p.add_argument("--fpb-scale", type=int, default=5)
p.add_argument("--kernel", required=True)
p.add_argument("--disk", required=True)
args = p.parse_args()

cache_hierarchy = PrivateL1SharedL2WalkCacheHierarchy(
    l1i_size=args.l1i, l1d_size=args.l1d, l2_size=args.l2
)
memory = DualChannelDDR4_2400(size="3GiB")

processor = SimpleSwitchableProcessor(
    starting_core_type=CPUTypes.KVM,
    switch_core_type=CPUTypes.O3,
    isa=ISA.X86,
    num_cores=args.cores,
)

# KVM cores: perf counters are often unavailable inside Docker.
for core in processor._switchable_cores["start"]:
    core.get_simobject().usePerf = False

# O3 cores: apply the pipeline configuration.
w = args.width
for core in processor._switchable_cores["switch"]:
    cpu = core.get_simobject()
    cpu.fetchWidth = w
    cpu.decodeWidth = w
    cpu.renameWidth = w
    cpu.dispatchWidth = w
    cpu.issueWidth = w
    # wbWidth는 바꾸지 않고 gem5 기본값(8)을 쓴다. width와 함께 2로 줄이면
    # load 응답이 몰릴 때 writeback 자리가 모자라 gem5가 assertion으로 죽는다
    # (iew.cc instToCommit -> timebuf.hh 'idx >= -past && idx <= future').
    cpu.commitWidth = w
    cpu.squashWidth = w
    cpu.numROBEntries = args.rob
    cpu.instQueues = [IQUnit(numEntries=args.iq)]
    cpu.LQEntries = args.lq
    cpu.SQEntries = args.sq
    # P2 params exist only in the patched gem5. Set them only when a P2
    # feature is on, so this config also runs on the original gem5.
    if args.spin_oracle_throttle or args.spin_detector or args.spin_detect_throttle:
        cpu.spinOracleThrottle = args.spin_oracle_throttle
        cpu.spinDetector = args.spin_detector
        cpu.spinDetectThrottle = args.spin_detect_throttle
        cpu.spinDetectWindow = args.spin_detect_window
        cpu.spinDetectThreshold = args.spin_detect_threshold
    if args.spin_gate:
        cpu.spinGate = True
        cpu.spinGateWakeLatency = args.spin_gate_wake_latency

board = X86Board(
    clk_freq=args.clock,
    processor=processor,
    memory=memory,
    cache_hierarchy=cache_hierarchy,
)

if args.benchmark == "waitbench":
    # Build the microbenchmark inside the guest with the same PARSEC barrier
    # source and gcc flags as streamcluster, then run it.
    _src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "..", "bench", "waitbench.cpp")).read()
    _P = "/home/gem5/parsec-benchmark"
    _H = f"{_P}/pkgs/libs/hooks/inst/amd64-linux.gcc-hooks"
    _F = ("-O3 -g -funroll-loops -fprefetch-loop-arrays -fpermissive "
          "-fno-exceptions -DENABLE_THREADS -pthread -DENABLE_PARSEC_HOOKS")
    command = (
        "mkdir -p /tmp/wb && cd /tmp/wb\n"
        f"cp {_P}/pkgs/kernels/streamcluster/src/parsec_barrier.cpp "
        f"{_P}/pkgs/kernels/streamcluster/src/parsec_barrier.hpp .\n"
        f"sed -i 's/SPIN_COUNTER_MAX=350\\*100;/SPIN_COUNTER_MAX={args.wb_spinmax};/' parsec_barrier.cpp\n"
        "grep -n 'SPIN_COUNTER_MAX=' parsec_barrier.cpp\n"
        "cat > waitbench.cpp <<'WBEOF'\n" + _src + "WBEOF\n"
        f"g++ {_F} -I{_H}/include -c parsec_barrier.cpp waitbench.cpp\n"
        f"g++ -pthread parsec_barrier.o waitbench.o {_H}/lib/libhooks.a -o wb\n"
        "objdump -d wb | grep -c 'cmp .*0x88b7'\n"
        + f"./wb {args.wb_args}\n" * (args.warmup_runs + 1)
        + "sleep 5\nm5 exit\n"
    )
elif args.benchmark in ("fpbench", "fpsuite"):
    # Build the false-positive microbenchmark inside the guest (PARSEC gcc
    # flags, -no-pie so the flagged PCs map to kernels with `nm`).
    _src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "..", "bench", args.benchmark + ".cpp")).read()
    _P = "/home/gem5/parsec-benchmark"
    _H = f"{_P}/pkgs/libs/hooks/inst/amd64-linux.gcc-hooks"
    _F = ("-O3 -g -funroll-loops -fprefetch-loop-arrays -fpermissive "
          "-fno-exceptions -no-pie -DENABLE_PARSEC_HOOKS")
    command = (
        "mkdir -p /tmp/fpb && cd /tmp/fpb\n"
        "cat > fpbench.cpp <<'FPBEOF'\n" + _src + "FPBEOF\n"
        f"g++ {_F} -I{_H}/include fpbench.cpp {_H}/lib/libhooks.a -o fpb\n"
        "echo FPB_NM_BEGIN; nm -n -C fpb | grep -E ' [TtWw] .*[ksw][0-9]+_'; echo FPB_NM_END\n"
        + f"./fpb {args.fpb_scale}\n" * (args.warmup_runs + 1)
        + "sleep 5\nm5 exit\n"
    )
else:
    run_cmd = (
        f"parsecmgmt -a run -p {args.benchmark} -c gcc-hooks "
        f"-i {args.size} -n {args.cores};"
    )
    pin_cmd = ""
    if args.pin_threads:
        _pin = open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                 "..", "bench", "pin_threads.c")).read()
        pin_cmd = (
            "mkdir -p /tmp/pin\ncat > /tmp/pin/pin.c <<'PINEOF'\n" + _pin + "PINEOF\n"
            "gcc -O2 -shared -fPIC /tmp/pin/pin.c -o /tmp/pin/pin.so -ldl -lpthread"
            " && export LD_PRELOAD=/tmp/pin/pin.so && echo '[pin] preload on'\n"
        )
    command = (
        pin_cmd +
        "cd /home/gem5/parsec-benchmark;"
        "source env.sh;"
        + run_cmd * (args.warmup_runs + 1)
        + "sleep 5;"
        "m5 exit;"
    )

board.set_kernel_disk_workload(
    kernel=KernelResource(local_path=args.kernel),
    disk_image=DiskImageResource(local_path=args.disk, root_partition="1"),
    readfile_contents=command,
)

roi = {}


def on_workbegin():
    for i in range(args.warmup_runs):
        print(f"[WARMUP] run {i + 1} ROI begin (KVM, not measured)")
        yield False
    print(f"[ROI] begin at tick {m5.curTick()}: switch KVM -> O3, reset stats")
    processor.switch()
    m5.stats.reset()
    if args.stat_period_us > 0:
        m5.stats.periodicStatDump(args.stat_period_us * 1_000_000)  # 1 us = 1e6 ticks
    for flag in filter(None, args.roi_debug_flags.split(",")):
        m5.debug.flags[flag].enable()
    if args.roi_max_ms > 0:
        m5.scheduleTickExitFromCurrent(int(args.roi_max_ms * 1e9))
    roi["begin"] = m5.curTick()
    roi["wall"] = time.time()
    yield False


def on_workend():
    for i in range(args.warmup_runs):
        print(f"[WARMUP] run {i + 1} ROI end")
        yield False
    roi["end"] = m5.curTick()
    print(f"[ROI] end at tick {roi['end']}: dump stats")
    m5.stats.dump()
    if args.benchmark in ("waitbench", "fpbench", "fpsuite"):
        # waitbench prints its per-round timing after the ROI. Keep the ROI
        # stats aside, switch back to KVM and run to `m5 exit` so the print
        # finishes. run_variant.sh puts stats_roi.txt back as stats.txt.
        import shutil
        shutil.copy(os.path.join(m5.options.outdir, "stats.txt"),
                    os.path.join(m5.options.outdir, "stats_roi.txt"))
        processor.switch()
        yield False
    yield True


simulator = Simulator(
    board=board,
    on_exit_event={
        ExitEvent.WORKBEGIN: on_workbegin(),
        ExitEvent.WORKEND: on_workend(),
    },
)

t0 = time.time()
simulator.run()

print(f"[DONE] exit cause: {simulator.get_last_exit_event_cause()}")
if "end" in roi:
    print(f"[DONE] ROI simulated time: {(roi['end'] - roi['begin']) / 1e12:.6f} s")
    print(f"[DONE] ROI wallclock: {time.time() - roi['wall']:.1f} s")
print(f"[DONE] total wallclock: {time.time() - t0:.1f} s")
