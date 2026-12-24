#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/time.h>

static int64_t now_us(void) {
    struct timeval tv;
    gettimeofday(&tv, NULL);
    return (int64_t)tv.tv_sec * 1000000LL + (int64_t)tv.tv_usec;
}

__attribute__((noinline))
static int64_t fib(int64_t n) {
    if (n <= 1) return n;
    return fib(n - 1) + fib(n - 2);
}

__attribute__((noinline))
static int64_t bench_sieve(int64_t limit) {
    uint8_t *flags = (uint8_t *)calloc((size_t)(limit + 1), 1);
    for (int64_t i = 2; i * i <= limit; i++) {
        if (flags[i] == 0) {
            for (int64_t j = i * i; j <= limit; j += i) {
                flags[j] = 1;
            }
        }
    }
    int64_t count = 0;
    for (int64_t k = 2; k <= limit; k++) {
        if (flags[k] == 0) count++;
    }
    free(flags);
    return count;
}

__attribute__((noinline))
static int64_t bench_matmul(int64_t n) {
    int64_t *a = (int64_t *)malloc((size_t)(n * n) * sizeof(int64_t));
    int64_t *b = (int64_t *)malloc((size_t)(n * n) * sizeof(int64_t));
    int64_t *c = (int64_t *)malloc((size_t)(n * n) * sizeof(int64_t));
    for (int64_t i = 0; i < n; i++) {
        for (int64_t j = 0; j < n; j++) {
            a[i * n + j] = (i * 31 + j * 17) & 255;
            b[i * n + j] = (i * 13 + j * 29) & 255;
        }
    }
    int64_t total = 0;
    for (int64_t i = 0; i < n; i++) {
        for (int64_t j = 0; j < n; j++) {
            int64_t sum = 0;
            for (int64_t k = 0; k < n; k++) {
                sum += a[i * n + k] * b[k * n + j];
            }
            c[i * n + j] = sum;
            total += sum;
        }
    }
    free(a); free(b); free(c);
    return total;
}

__attribute__((noinline))
static int64_t bench_lcg(int64_t iters) {
    int64_t x = 123456789;
    int64_t acc = 0;
    for (int64_t i = 0; i < iters; i++) {
        x = (x * 1664525 + 1013904223) & 2147483647LL;
        acc = (acc + (x ^ (x >> 7))) & 2147483647LL;
    }
    return acc;
}

int main(void) {
    volatile int64_t n_fib = 38;
    volatile int64_t n_sieve = 5000000;
    volatile int64_t n_mat = 300;
    volatile int64_t n_lcg = 20000000;

    int64_t t0 = now_us();
    int64_t r1 = fib(n_fib);
    int64_t d1 = now_us() - t0;

    int64_t t1 = now_us();
    int64_t r2 = bench_sieve(n_sieve);
    int64_t d2 = now_us() - t1;

    int64_t t2 = now_us();
    int64_t r3 = bench_matmul(n_mat);
    int64_t d3 = now_us() - t2;

    int64_t t3 = now_us();
    int64_t r4 = bench_lcg(n_lcg);
    int64_t d4 = now_us() - t3;

    printf("fib38=%lld (%lld us)\n", (long long)r1, (long long)d1);
    printf("sieve5M=%lld (%lld us)\n", (long long)r2, (long long)d2);
    printf("matmul300=%lld (%lld us)\n", (long long)r3, (long long)d3);
    printf("lcg20M=%lld (%lld us)\n", (long long)r4, (long long)d4);
    return 0;
}
