// P2 false-positive suite (1 thread).
//
//  k??_*  : 30 ordinary computations, each built at -O3 and at -O0 (60 cases).
//           None of them waits, so every detection is a false positive.
//           The list was fixed before any detector was run on it.
//  s?_*<N>: sweeps that change one property at a time, to find the boundary
//           at which a detector starts to flag a computation.
//  w?_*   : real wait loops (positive controls).
//
// Every kernel is its own noinline function; the guest prints `nm`, so a
// flagged back-edge PC maps to one kernel. Time is taken with the TSC.
#include <cstdio>
#include <cstdlib>
#include <cstdint>
#include <cstring>
#include <x86intrin.h>
#include <unistd.h>
#ifdef ENABLE_PARSEC_HOOKS
#include <hooks.h>
#endif
typedef uint64_t u64; typedef uint32_t u32; typedef uint8_t u8;
#define N3 __attribute__((noinline, noclone))
#define N0 __attribute__((noinline, noclone, optimize("O0")))

static u64 sink;
static volatile int never_set = 0;
static volatile u64 vsink;
struct Node { Node *next; u64 v; };
static u32 arr[4096], arr2[4096], crct[256], hist[256], sorted[1024], ht[1024];
static u8 text[4096], text2[4096];
static double ma[24][24], mb[24][24], mc[24][24], m3a[3][3], m3b[3][3], m3c[3][3];
static double coef[5] = {1.5, -0.25, 0.125, 2.0, -1.0}, va[4] = {1, 2, 3, 4}, vb[4] = {4, 3, 2, 1};
static float sig[1024], out[1024], tap[4] = {.1f, .2f, .3f, .4f};
static Node ring4[4], ring512[512];
static u32 six[6], s64[64];

// KERNEL(name, body): the same source at -O3 and -O0
#define KERNEL(name, ...)                                                  \
    N3 u64 name##_O3(long n) __VA_ARGS__                                   \
    N0 u64 name##_O0(long n) __VA_ARGS__

KERNEL(k01_lcg, { u64 x = 1; for (long i = 0; i < n; i++) x = x * 6364136223846793005ULL + 1442695040888963407ULL; return x; })
KERNEL(k02_xorshift, { u64 x = 88172645463325252ULL; for (long i = 0; i < n; i++) { x ^= x << 13; x ^= x >> 7; x ^= x << 17; } return x; })
KERNEL(k03_collatz, { u64 s = 0; for (long i = 1; i < n / 60; i++) { u64 x = i; while (x != 1) { x = (x & 1) ? 3 * x + 1 : x / 2; s++; } } return s; })
KERNEL(k04_gcd, { u64 s = 0; for (long i = 1; i < n / 8; i++) { u64 a = 1000003 + i, b = i * 7 + 1; while (b) { u64 t = a % b; a = b; b = t; } s += a; } return s; })
KERNEL(k05_prime, { u64 c = 0; for (long p = 10007; p < 10007 + n / 40; p += 2) { int ok = 1; for (long d = 3; d * d <= p; d += 2) if (p % d == 0) { ok = 0; break; } c += ok; } return c; })
KERNEL(k06_fib, { u64 a = 0, b = 1; for (long i = 0; i < n; i++) { u64 t = a + b; a = b; b = t; } return a; })
KERNEL(k07_popcount, { u64 s = 0; for (long i = 0; i < n / 16; i++) { u64 x = i * 0x9E3779B97F4A7C15ULL; while (x) { x &= x - 1; s++; } } return s; })
KERNEL(k08_isqrt, { u64 s = 0; for (long i = 1; i < n / 12; i++) { u64 v = i * 12345, x = v, y = (x + 1) / 2; while (y < x) { x = y; y = (x + v / x) / 2; } s += x; } return s; })
KERNEL(k09_leibniz, { double s = 0, g = 1; for (long i = 0; i < n; i++) { s += g / (2 * i + 1); g = -g; } return (u64)(s * 1e9); })
KERNEL(k10_mandelbrot, { u64 s = 0; for (long p = 0; p < n / 100; p++) { double cr = -0.7 + p * 1e-5, ci = 0.1, r = 0, i = 0; for (int k = 0; k < 100 && r * r + i * i < 4; k++) { double t = r * r - i * i + cr; i = 2 * r * i + ci; r = t; s++; } } return s; })
KERNEL(k11_horner, { double s = 0; for (long i = 0; i < n / 5; i++) { double x = i * 1e-4, y = 0; for (int k = 0; k < 5; k++) y = y * x + coef[k]; s += y; } return (u64)s; })
KERNEL(k12_crc_bitwise, { u32 c = ~0u; for (long i = 0; i < n / 8; i++) { c ^= text[i & 4095]; for (int k = 0; k < 8; k++) c = (c >> 1) ^ (0xEDB88320u & (0u - (c & 1))); } return c; })
KERNEL(k13_crc_table, { u32 c = ~0u; for (long i = 0; i < n; i++) c = crct[(c ^ text[i & 4095]) & 255] ^ (c >> 8); return c; })
KERNEL(k14_fill, { for (long r = 0; r < n / 4096 + 1; r++) for (int i = 0; i < 4096; i++) arr2[i] = (u32)(i + r); return arr2[77]; })
KERNEL(k15_copy, { for (long r = 0; r < n / 4096 + 1; r++) { for (int i = 0; i < 4096; i++) text2[i] = text[i]; text[r & 4095]++; } return text2[77]; })
KERNEL(k16_array_sum, { u64 s = 0; for (long r = 0; r < n / 4096 + 1; r++) { for (int i = 0; i < 4096; i++) s += arr[i]; arr[r & 4095]++; } return s; })
KERNEL(k17_matmul3, { for (long r = 0; r < n / 27; r++) { for (int i = 0; i < 3; i++) for (int j = 0; j < 3; j++) { double t = 0; for (int k = 0; k < 3; k++) t += m3a[i][k] * m3b[k][j]; m3c[i][j] = t; } m3a[0][0] += 1e-3; } return (u64)m3c[1][1]; })
KERNEL(k18_matmul24, { for (long r = 0; r < n / 13824 + 1; r++) for (int i = 0; i < 24; i++) for (int j = 0; j < 24; j++) { double t = 0; for (int k = 0; k < 24; k++) t += ma[i][k] * mb[k][j]; mc[i][j] = t; } return (u64)mc[1][1]; })
KERNEL(k19_sort6, { u64 s = 0; for (long r = 0; r < n / 20; r++) { for (int i = 0; i < 6; i++) six[i] = (u32)((r + i) * 2654435761u); for (int i = 0; i < 5; i++) for (int j = 0; j < 5 - i; j++) if (six[j] > six[j + 1]) { u32 t = six[j]; six[j] = six[j + 1]; six[j + 1] = t; } s += six[2]; } return s; })
KERNEL(k20_sort64, { u64 s = 0; for (long r = 0; r < n / 1024 + 1; r++) { for (int i = 0; i < 64; i++) s64[i] = (u32)((r + i) * 2654435761u); for (int i = 1; i < 64; i++) { u32 v = s64[i]; int j = i - 1; while (j >= 0 && s64[j] > v) { s64[j + 1] = s64[j]; j--; } s64[j + 1] = v; } s += s64[9]; } return s; })
KERNEL(k21_bsearch, { u64 s = 0; for (long r = 0; r < n / 10; r++) { u32 key = (u32)(r * 2654435761u) >> 20; int lo = 0, hi = 1023; while (lo < hi) { int m = (lo + hi) / 2; if (sorted[m] < key) lo = m + 1; else hi = m; } s += lo; } return s; })
KERNEL(k22_list4, { u64 s = 0; Node *p = ring4; for (long i = 0; i < n; i++) { s = s * 3 + p->v; p = p->next; } return s; })
KERNEL(k23_list512, { u64 s = 0; Node *p = ring512; for (long i = 0; i < n; i++) { s += p->v; p = p->next; } return s; })
KERNEL(k24_strlen, { u64 s = 0; for (long r = 0; r < n / 2048 + 1; r++) { const u8 *p = text + (r & 7); while (*p) p++; s += p - text; } return s; })
KERNEL(k25_memcmp8, { u64 s = 0; for (long r = 0; r < n / 8; r++) { int k = 0; while (k < 8 && text[k] == text2[k]) k++; s += k; asm volatile("" ::: "memory"); } return s; })
KERNEL(k26_histogram, { for (long i = 0; i < n; i++) hist[text[i & 4095]]++; return hist[65]; })
KERNEL(k27_fir4, { for (long r = 0; r < n / 4096 + 1; r++) { for (int i = 0; i < 1020; i++) { float t = 0; for (int k = 0; k < 4; k++) t += sig[i + k] * tap[k]; out[i] = t; } sig[r & 1023] += 1; } return (u64)out[7]; })
KERNEL(k28_hash_probe, { u64 s = 0; for (long r = 0; r < n / 4; r++) { u32 h = (u32)(r * 2654435761u) >> 22; for (int t = 0; t < 8 && ht[h] && ht[h] != (u32)r; t++) h = (h + 1) & 1023; s += h; } return s; })
KERNEL(k29_dot4, { double s = 0; for (long r = 0; r < n / 4; r++) { double t = 0; for (int k = 0; k < 4; k++) t += va[k] * vb[k]; s = s * 0.5 + t; asm volatile("" ::: "memory"); } return (u64)s; })
KERNEL(k30_modpow, { u64 s = 0; for (long r = 1; r < n / 32; r++) { u64 b = r, e = 65537 + r, m = 1000000007, a = 1; while (e) { if (e & 1) a = a * b % m; b = b * b % m; e >>= 1; } s += a; } return s; })

// --- sweeps ----------------------------------------------------------------
// s1: M distinct load addresses, nothing stored
template <int M> N3 u64 s1_loads(long n)
{ u64 a = 0; for (long i = 0; i < n / M; i++) { for (int j = 0; j < M; j++) a = a * 7 + *(volatile u32 *)&arr[j * 16]; } return a; }
// s2: K memory counters, each with its own constant step
template <int K> N3 u64 s2_counters(long n)
{ volatile u64 c[16]; for (int j = 0; j < K; j++) c[j] = j; for (long i = 0; i < n / K; i++) { for (int j = 0; j < K; j++) c[j] = c[j] + j + 1; } return c[0] + c[K - 1]; }
// s3: one irregular value stored every G iterations of register work
template <int G> N3 u64 s3_gap(long n)
{ u64 a = 1; for (long i = 0; i < n / G; i++) { for (int j = 0; j < G; j++) { a = a * 31 + 7; asm volatile("" : "+r"(a)); } vsink = a; } return a; }

// --- real wait loops ---------------------------------------------------------
N3 u64 w1_reg(long n) { long i = 0; while (!never_set && i < n) i++; return i; }
N3 u64 w2_volatile(long n) { volatile long i = 0; while (!never_set && i < n) i = i + 1; return i; }
N3 u64 w3_pause(long n) { long i = 0; while (!never_set && i < n) { _mm_pause(); i++; } return i; }
N0 u64 w4_O0(long n) { long i = 0; while (!never_set && i < n) i++; return i; }
N3 u64 w5_down(long n) { volatile long i = n; while (!never_set && i > 0) i = i - 1; return i; }

static const char *names[128]; static u64 cyc[128], val[128]; static int nk;
#define RUN(nm_, e) do { u64 t0 = __rdtsc(); u64 v = (u64)(e); u64 t1 = __rdtsc(); \
    names[nk] = nm_; val[nk] = v; cyc[nk++] = t1 - t0; sink += v; } while (0)
#define BOTH(k) RUN(#k "_O3", k##_O3(n)); RUN(#k "_O0", k##_O0(n))

static void init()
{
    for (int i = 0; i < 4096; i++) { arr[i] = i * 2654435761u; arr2[i] = 0; text[i] = text2[i] = 1 + (i * 31) % 250; }
    text[2047] = 0;
    for (u32 i = 0; i < 256; i++) { u32 c = i; for (int k = 0; k < 8; k++) c = (c >> 1) ^ (0xEDB88320u & (0u - (c & 1))); crct[i] = c; hist[i] = 0; }
    for (int i = 0; i < 1024; i++) { sorted[i] = i * 4; ht[i] = (i % 3) ? i + 1000000 : 0; sig[i] = i * 0.5f; }
    for (int i = 0; i < 24; i++) for (int j = 0; j < 24; j++) { ma[i][j] = i + j; mb[i][j] = i - j; }
    for (int i = 0; i < 3; i++) for (int j = 0; j < 3; j++) { m3a[i][j] = i + j + 1; m3b[i][j] = i * j + 1; }
    for (int i = 0; i < 4; i++) { ring4[i].next = &ring4[(i + 1) & 3]; ring4[i].v = i + 1; }
    for (int i = 0; i < 512; i++) { ring512[i].next = &ring512[(i * 5 + 1) & 511]; ring512[i].v = i; }
}

int main(int argc, char **argv)
{
    long n = (argc > 1 ? atol(argv[1]) : 1) * 10000;
    init();
#ifdef ENABLE_PARSEC_HOOKS
    __parsec_bench_begin(__parsec_streamcluster);
    __parsec_roi_begin();
#endif
    usleep(20000);      // let the KVM -> O3 switch take effect
    BOTH(k01_lcg); BOTH(k02_xorshift); BOTH(k03_collatz); BOTH(k04_gcd); BOTH(k05_prime);
    BOTH(k06_fib); BOTH(k07_popcount); BOTH(k08_isqrt); BOTH(k09_leibniz); BOTH(k10_mandelbrot);
    BOTH(k11_horner); BOTH(k12_crc_bitwise); BOTH(k13_crc_table); BOTH(k14_fill); BOTH(k15_copy);
    BOTH(k16_array_sum); BOTH(k17_matmul3); BOTH(k18_matmul24); BOTH(k19_sort6); BOTH(k20_sort64);
    BOTH(k21_bsearch); BOTH(k22_list4); BOTH(k23_list512); BOTH(k24_strlen); BOTH(k25_memcmp8);
    BOTH(k26_histogram); BOTH(k27_fir4); BOTH(k28_hash_probe); BOTH(k29_dot4); BOTH(k30_modpow);
#define S(f, k) RUN(#f "<" #k ">", f<k>(n))
    S(s1_loads, 1); S(s1_loads, 2); S(s1_loads, 4); S(s1_loads, 6); S(s1_loads, 7); S(s1_loads, 8); S(s1_loads, 9); S(s1_loads, 16);
    S(s2_counters, 1); S(s2_counters, 2); S(s2_counters, 3); S(s2_counters, 4); S(s2_counters, 5); S(s2_counters, 8);
    S(s3_gap, 4); S(s3_gap, 8); S(s3_gap, 16); S(s3_gap, 32); S(s3_gap, 64); S(s3_gap, 128); S(s3_gap, 256);
    RUN("w1_reg", w1_reg(n)); RUN("w2_volatile", w2_volatile(n)); RUN("w3_pause", w3_pause(n)); RUN("w4_O0", w4_O0(n)); RUN("w5_down", w5_down(n));
    usleep(1000);
#ifdef ENABLE_PARSEC_HOOKS
    __parsec_roi_end();
    __parsec_bench_end();
#endif
    for (int k = 0; k < nk; k++) printf("FPS %s cycles %llu value %llu\n", names[k], (unsigned long long)cyc[k], (unsigned long long)val[k]);
    printf("FPS sink %llu\n", (unsigned long long)sink);
    return 0;
}
