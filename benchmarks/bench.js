function fib(n) {
  if (n <= 1) return n;
  return fib(n - 1) + fib(n - 2);
}

function benchSieve(limit) {
  const flags = new Uint8Array(limit + 1);
  for (let i = 2; i * i <= limit; i++) {
    if (flags[i] === 0) {
      for (let j = i * i; j <= limit; j += i) {
        flags[j] = 1;
      }
    }
  }
  let count = 0;
  for (let k = 2; k <= limit; k++) {
    if (flags[k] === 0) count++;
  }
  return count;
}

function benchMatmul(n) {
  const a = new Int32Array(n * n);
  const b = new Int32Array(n * n);
  const c = new Float64Array(n * n);
  for (let i = 0; i < n; i++) {
    for (let j = 0; j < n; j++) {
      a[i * n + j] = (i * 31 + j * 17) & 255;
      b[i * n + j] = (i * 13 + j * 29) & 255;
    }
  }
  let total = 0;
  for (let i = 0; i < n; i++) {
    for (let j = 0; j < n; j++) {
      let sum = 0;
      for (let k = 0; k < n; k++) {
        sum += a[i * n + k] * b[k * n + j];
      }
      c[i * n + j] = sum;
      total += sum;
    }
  }
  return total;
}

function benchLcg(iters) {
  let x = 123456789;
  let acc = 0;
  for (let i = 0; i < iters; i++) {
    x = (Math.imul(x, 1664525) + 1013904223) & 2147483647;
    acc = (acc + (x ^ (x >> 7))) & 2147483647;
  }
  return acc;
}

function nowUs() {
  return Number(process.hrtime.bigint() / 1000n);
}

const t0 = nowUs();
const r1 = fib(38);
const d1 = nowUs() - t0;

const t1 = nowUs();
const r2 = benchSieve(5000000);
const d2 = nowUs() - t1;

const t2 = nowUs();
const r3 = benchMatmul(300);
const d3 = nowUs() - t2;

const t3 = nowUs();
const r4 = benchLcg(20000000);
const d4 = nowUs() - t3;

console.log(`fib38=${r1} (${d1} us)`);
console.log(`sieve5M=${r2} (${d2} us)`);
console.log(`matmul300=${r3} (${d3} us)`);
console.log(`lcg20M=${r4} (${d4} us)`);
