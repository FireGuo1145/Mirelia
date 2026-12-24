use std::hint::black_box;
use std::time::Instant;

#[inline(never)]
fn fib(n: i64) -> i64 {
    if n <= 1 { return n; }
    fib(n - 1) + fib(n - 2)
}

#[inline(never)]
fn bench_sieve(limit: usize) -> i64 {
    let mut flags = vec![0u8; limit + 1];
    let mut i = 2usize;
    while i * i <= limit {
        if flags[i] == 0 {
            let mut j = i * i;
            while j <= limit {
                flags[j] = 1;
                j += i;
            }
        }
        i += 1;
    }
    let mut count = 0i64;
    for k in 2..=limit {
        if flags[k] == 0 { count += 1; }
    }
    count
}

#[inline(never)]
fn bench_matmul(n: usize) -> i64 {
    let mut a = vec![0i64; n * n];
    let mut b = vec![0i64; n * n];
    let mut c = vec![0i64; n * n];
    for i in 0..n {
        for j in 0..n {
            a[i * n + j] = ((i * 31 + j * 17) & 255) as i64;
            b[i * n + j] = ((i * 13 + j * 29) & 255) as i64;
        }
    }
    let mut total = 0i64;
    for i in 0..n {
        for j in 0..n {
            let mut sum = 0i64;
            for k in 0..n {
                sum += a[i * n + k] * b[k * n + j];
            }
            c[i * n + j] = sum;
            total += sum;
        }
    }
    total
}

#[inline(never)]
fn bench_lcg(iters: i64) -> i64 {
    let mut x: i64 = 123456789;
    let mut acc: i64 = 0;
    for _ in 0..iters {
        x = (x.wrapping_mul(1664525).wrapping_add(1013904223)) & 2147483647;
        acc = (acc + (x ^ (x >> 7))) & 2147483647;
    }
    acc
}

fn main() {
    let t0 = Instant::now();
    let r1 = fib(black_box(38));
    let d1 = t0.elapsed().as_micros();

    let t1 = Instant::now();
    let r2 = bench_sieve(black_box(5_000_000));
    let d2 = t1.elapsed().as_micros();

    let t2 = Instant::now();
    let r3 = bench_matmul(black_box(300));
    let d3 = t2.elapsed().as_micros();

    let t3 = Instant::now();
    let r4 = bench_lcg(black_box(20_000_000));
    let d4 = t3.elapsed().as_micros();

    println!("fib38={} ({} us)", r1, d1);
    println!("sieve5M={} ({} us)", r2, d2);
    println!("matmul300={} ({} us)", r3, d3);
    println!("lcg20M={} ({} us)", r4, d4);
}
