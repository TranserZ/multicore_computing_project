// P2 wait-length microbenchmark.
//
// T threads run R rounds. In every round each thread does BASE sweeps of
// work, and one thread (round % T) does EXTRA more sweeps. Then all threads
// meet at a PARSEC barrier (the same parsec_barrier.cpp that streamcluster
// uses, built with the same PARSEC gcc flags). The other T-1 threads
// therefore wait about EXTRA sweeps at the barrier in every round.
//
// One sweep = one pass over a private 16 KiB array (a[j] = a[j]*3 + 1).
// It loads and stores new addresses, so it is not a spin loop.
//
// usage: waitbench T R BASE EXTRA
#include <cstdio>
#include <cstdlib>
#include <cstdint>
#include <pthread.h>
#include <x86intrin.h>
#include <unistd.h>
#include "parsec_barrier.hpp"
#ifdef ENABLE_PARSEC_HOOKS
#include <hooks.h>
#endif

static int T, R;
static long BASE, EXTRA;
static pthread_barrier_t bar;

static const int N = 4096;
struct alignas(64) Buf { uint32_t a[N]; };
static Buf *bufs;
static volatile uint32_t sink[64 * 16];
// per-round timestamps (TSC): arrival at and departure from the barrier
static uint64_t *t_arr, *t_dep;
#define TA(t, r) t_arr[(size_t)(r) * T + (t)]
#define TD(t, r) t_dep[(size_t)(r) * T + (t)]

static void
work(uint32_t *a, long sweeps)
{
    for (long s = 0; s < sweeps; s++) {
        for (int j = 0; j < N; j++)
            a[j] = a[j] * 3u + 1u;
        // keep each sweep in memory: no loop interchange, no register-only loop
        asm volatile("" ::: "memory");
    }
}

static void *
worker(void *arg)
{
    long id = (long)arg;
    uint32_t *a = bufs[id].a;
    for (int r = 0; r < R; r++) {
        work(a, BASE + ((r % T) == id ? EXTRA : 0));
        TA(id, r) = __rdtsc();
        pthread_barrier_wait(&bar);
        TD(id, r) = __rdtsc();
    }
    sink[id * 16] = a[id];
    return nullptr;
}

int
main(int argc, char **argv)
{
    if (argc != 5) {
        fprintf(stderr, "usage: %s T R BASE EXTRA\n", argv[0]);
        return 1;
    }
    T = atoi(argv[1]); R = atoi(argv[2]);
    BASE = atol(argv[3]); EXTRA = atol(argv[4]);
    bufs = new Buf[T];
    for (int t = 0; t < T; t++)
        for (int j = 0; j < N; j++)
            bufs[t].a[j] = t + j;
    t_arr = new uint64_t[(size_t)T * R];
    t_dep = new uint64_t[(size_t)T * R];
    pthread_barrier_init(&bar, nullptr, T);
    pthread_t th[64];
#ifdef ENABLE_PARSEC_HOOKS
    __parsec_bench_begin(__parsec_streamcluster);
    __parsec_roi_begin();
#endif
    uint64_t tsc0 = __rdtsc();
    for (long t = 0; t < T; t++)
        pthread_create(&th[t], nullptr, worker, (void *)t);
    for (int t = 0; t < T; t++)
        pthread_join(th[t], nullptr);
    uint64_t tsc1 = __rdtsc();
#ifdef ENABLE_PARSEC_HOOKS
    __parsec_roi_end();
    __parsec_bench_end();
#endif
    printf("waitbench T=%d R=%d BASE=%ld EXTRA=%ld done %u\n",
           T, R, BASE, EXTRA, sink[0]);
    // Per round: last = last arrival; wait = mean (last - arrival) of the
    // others; exit = mean / max (departure - last) over all threads, i.e.
    // how long after the barrier opened each thread got out.
    printf("WB tsc_total %llu\n", (unsigned long long)(tsc1 - tsc0));
    for (int r = 0; r < R; r++) {
        uint64_t last = 0, first = ~0ull;
        for (int t = 0; t < T; t++) {
            if (TA(t, r) > last) last = TA(t, r);
            if (TA(t, r) < first) first = TA(t, r);
        }
        double wsum = 0, esum = 0; uint64_t emax = 0;
        for (int t = 0; t < T; t++) {
            if (TA(t, r) != last) wsum += (double)(last - TA(t, r));
            uint64_t e = TD(t, r) > last ? TD(t, r) - last : 0;
            esum += (double)e; if (e > emax) emax = e;
        }
        printf("WB r %d skew %llu wait %.0f exit_mean %.0f exit_max %llu\n", r,
               (unsigned long long)(last - first), wsum / (T - 1), esum / T,
               (unsigned long long)emax);
        fflush(stdout);
        usleep(3000);   // after the ROI (KVM): keep the serial console from dropping lines
    }
    return 0;
}
