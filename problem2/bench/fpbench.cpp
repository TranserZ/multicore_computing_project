// P2 false-positive microbenchmark (1 thread).
//
// Runs loops that a spin detector might confuse with a wait loop, plus two
// real wait loops as positive controls. Each kernel is its own noinline
// function so a flagged back-edge PC can be mapped to a kernel by address
// (the binary is built with -no-pie, and the guest prints `nm` output).
// Each kernel prints its elapsed TSC cycles, so the slowdown caused by a
// detector's action (fetch throttle) can be read per kernel.
//
// usage: fpbench SCALE      (iterations of every kernel scale with SCALE)
#include <cstdio>
#include <cstdlib>
#include <cstdint>
#include <x86intrin.h>
#include <unistd.h>
#ifdef ENABLE_PARSEC_HOOKS
#include <hooks.h>
#endif

#define NOINL __attribute__((noinline))
#define O0 __attribute__((noinline, optimize("O0")))

static long S = 1;
static uint64_t sink;
static volatile int never_set = 0;    // the flag a wait loop polls
static uint32_t table4[4] = {3, 5, 7, 11};
static uint32_t arr[4096];

// --- false-positive candidates (real computation) -------------------------

// K1: register-only computation (random numbers in registers).
NOINL uint64_t k1_reg_lcg(long n)
{
    uint64_t x = 88172645463325252ULL, acc = 0;
    for (long i = 0; i < n; i++) {
        x = x * 6364136223846793005ULL + 1442695040888963407ULL;
        acc ^= x >> 29;
    }
    return acc;
}

// K2: volatile loop counter, real work in registers.
NOINL uint64_t k2_volatile_counter(long n)
{
    uint64_t acc = 1;
    for (volatile long i = 0; i < n; i++)
        acc = acc * 3 + 7;
    return acc;
}

// K3: -O0 loop, every variable on the stack, all updates linear.
O0 uint64_t k3_o0_linear(long n)
{
    long x = 0, y = 100;
    for (long i = 0; i < n; i++) {
        x += 3;
        y += 5;
    }
    return x + y;
}

// K4: -O0 loop, stack variables, a non-linear update (negative control).
O0 uint64_t k4_o0_nonlinear(long n)
{
    uint64_t x = 1;
    for (long i = 0; i < n; i++)
        x = x * 31 + i;
    return x;
}

// K5: array update, new addresses every iteration (negative control).
NOINL uint64_t k5_array(long n)
{
    for (long s = 0; s < n; s++) {
        for (int j = 0; j < 4096; j++)
            arr[j] = arr[j] * 3u + 1u;
        asm volatile("" ::: "memory");
    }
    return arr[17];
}

// K6: reduction over a 4-entry table (few load addresses, no stores).
NOINL uint64_t k6_small_table(long n, const uint32_t *t, int m)
{
    uint64_t acc = 0;
    for (long i = 0; i < n; i++) {
        for (int j = 0; j < m; j++)
            acc = acc * 7 + t[j];
        asm volatile("" ::: "memory");
    }
    return acc;
}

// K7: -O0 loop that adds a table entry: stack counter + constant load.
O0 uint64_t k7_o0_sum_const(long n, const uint32_t *t)
{
    uint64_t x = 0;
    for (long i = 0; i < n; i++)
        x += t[0];
    return x;
}

// --- true wait loops (positive controls) ---------------------------------

// W1: spin on a flag with a register counter (Wells catches this).
NOINL long w1_spin_reg(long n)
{
    long i = 0;
    while (!never_set && i < n)
        i++;
    return i;
}

// W2: spin on a flag with a volatile counter (same as parsec_barrier).
NOINL long w2_spin_volatile(long n)
{
    volatile long i = 0;
    while (!never_set && i < n)
        i = i + 1;
    return i;
}

// Results are printed after the ROI: printing inside it loses lines on the
// simulated serial port ("too much work for irq4").
static const char *names[16];
static uint64_t cyc[16];
static int nk = 0;

#define RUN(name, expr)                                                    \
    do {                                                                   \
        uint64_t t0 = __rdtsc();                                           \
        sink += (uint64_t)(expr);                                          \
        uint64_t t1 = __rdtsc();                                           \
        names[nk] = name; cyc[nk++] = t1 - t0;                             \
    } while (0)

int main(int argc, char **argv)
{
    S = argc > 1 ? atol(argv[1]) : 1;
    volatile int m = 4;     // table size not known at compile time
#ifdef ENABLE_PARSEC_HOOKS
    __parsec_bench_begin(__parsec_streamcluster);   // label only
    __parsec_roi_begin();
#endif
    // The KVM -> O3 switch takes effect a little after the ROI begins.
    // Sleep (idle, cheap to simulate) so every kernel runs on O3.
    usleep(20000);
    RUN("k1_reg_lcg",         k1_reg_lcg(20000 * S));
    RUN("k2_volatile_counter", k2_volatile_counter(20000 * S));
    RUN("k3_o0_linear",       k3_o0_linear(20000 * S));
    RUN("k4_o0_nonlinear",    k4_o0_nonlinear(20000 * S));
    RUN("k5_array",           k5_array(5 * S));
    RUN("k6_small_table",     k6_small_table(5000 * S, table4, m));
    RUN("k7_o0_sum_const",    k7_o0_sum_const(20000 * S, table4));
    RUN("w1_spin_reg",        w1_spin_reg(20000 * S));
    RUN("w2_spin_volatile",   w2_spin_volatile(20000 * S));
    usleep(1000);
#ifdef ENABLE_PARSEC_HOOKS
    __parsec_roi_end();
    __parsec_bench_end();
#endif
    for (int k = 0; k < nk; k++)
        printf("FPB %-20s cycles %llu\n", names[k], (unsigned long long)cyc[k]);
    printf("FPB sink %llu\n", (unsigned long long)sink);
    return 0;
}
