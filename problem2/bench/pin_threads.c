/*
 * 진단용: 프로그램이 만드는 스레드를 만든 순서대로 코어 0, 1, 2, ... 에 하나씩 고정한다.
 * LD_PRELOAD로 끼워 넣는다 (gem5_config_p2.py --pin-threads). 벤치마크 소스는 고치지 않는다.
 * 목적: 8코어 기준선의 큰 실행 간 차이가 "스레드가 한 코어에 겹쳐 올라가고 다른 코어가 비는" 배치
 * 때문인지 확인한다. 고정하면 겹칠 수 없으므로, 차이가 사라지면 배치가 원인이다.
 * ROI 안에서는 아무것도 출력하지 않고, 프로세스가 끝날 때 고정한 스레드 수만 한 줄 출력한다.
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <pthread.h>
#include <sched.h>
#include <stdio.h>
#include <unistd.h>

static int (*real_create)(pthread_t *, const pthread_attr_t *, void *(*)(void *), void *);
static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
static int count;
static long ncpu;

int pthread_create(pthread_t *t, const pthread_attr_t *a, void *(*fn)(void *), void *arg)
{
    if (!real_create)
        real_create = dlsym(RTLD_NEXT, "pthread_create");
    int r = real_create(t, a, fn, arg);
    if (r == 0) {
        pthread_mutex_lock(&lock);
        if (!ncpu)
            ncpu = sysconf(_SC_NPROCESSORS_ONLN);
        int k = count++;
        pthread_mutex_unlock(&lock);
        cpu_set_t s;
        CPU_ZERO(&s);
        CPU_SET(k % ncpu, &s);
        pthread_setaffinity_np(*t, sizeof s, &s);
    }
    return r;
}

__attribute__((destructor)) static void report(void)
{
    if (count)
        fprintf(stderr, "[pin] pinned %d threads over %ld cpus\n", count, ncpu);
}
