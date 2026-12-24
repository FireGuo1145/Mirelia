import time

def fib(n):
    if n <= 1:
        return n
    return fib(n - 1) + fib(n - 2)

def bench_sieve(limit):
    flags = bytearray(limit + 1)
    i = 2
    while i * i <= limit:
        if flags[i] == 0:
            j = i * i
            while j <= limit:
                flags[j] = 1
                j += i
        i += 1
    count = 0
    for k in range(2, limit + 1):
        if flags[k] == 0:
            count += 1
    return count

def bench_matmul(n):
    a = [(i * 31 + j * 17) & 255 for i in range(n) for j in range(n)]
    b = [(i * 13 + j * 29) & 255 for i in range(n) for j in range(n)]
    c = [0] * (n * n)
    total = 0
    for i in range(n):
        row_i = i * n
        for j in range(n):
            s = 0
            for k in range(n):
                s += a[row_i + k] * b[k * n + j]
            c[row_i + j] = s
            total += s
    return total

def bench_lcg(iters):
    x = 123456789
    acc = 0
    for _ in range(iters):
        x = (x * 1664525 + 1013904223) & 2147483647
        acc = (acc + (x ^ (x >> 7))) & 2147483647
    return acc

t0 = time.perf_counter_ns()
r1 = fib(38)
d1 = (time.perf_counter_ns() - t0) // 1000

t1 = time.perf_counter_ns()
r2 = bench_sieve(5000000)
d2 = (time.perf_counter_ns() - t1) // 1000

t2 = time.perf_counter_ns()
r3 = bench_matmul(300)
d3 = (time.perf_counter_ns() - t2) // 1000

t3 = time.perf_counter_ns()
r4 = bench_lcg(20000000)
d4 = (time.perf_counter_ns() - t3) // 1000

print(f"fib38={r1} ({d1} us)")
print(f"sieve5M={r2} ({d2} us)")
print(f"matmul300={r3} ({d3} us)")
print(f"lcg20M={r4} ({d4} us)")
