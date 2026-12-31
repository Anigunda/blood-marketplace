#!/usr/bin/env python3
"""BloodSheet benchmark: same workloads before/after, median of N runs.

Usage: python3 scripts/bench.py [binary] [runs]
Workloads are generated deterministically in /tmp/bloodsheet-bench/.
Reports median wall ms, peak child RSS (wait4 ru_maxrss), output bytes+sha256.
"""
import ctypes, gc, hashlib, json, os, statistics, sys, time

BIN = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.join(
    os.path.dirname(__file__), "..", "bloodsheet")
RUNS = int(sys.argv[2]) if len(sys.argv) > 2 else 5
DIR = "/tmp/bloodsheet-bench"
os.makedirs(DIR, exist_ok=True)

def write(name, text):
    p = os.path.join(DIR, name)
    with open(p, "w") as f:
        f.write(text)
    return p

# 20k x 5 plain CSV (load + evaluated export)
plain = write("plain20k.csv", "id,name,qty,price,city\n" + "".join(
    f"{i},item{i},{i % 97},{(i % 500) + 1}.5,City{i % 40}\n" for i in range(1, 20001)))
# 10k formula rows: C = A*B, D = C*1.18 rounded
formulas = write("formulas10k.csv", "a,b,total,gst\n" + "".join(
    f"{i},{i % 89 + 1},=A{r}*B{r},=ROUND(C{r}*1.18,2)\n"
    for r, i in enumerate(range(1, 10001), start=2)))
# 20k numbers + 200 x SUM over the whole column
range_csv = write("range20k.csv", "".join(
    f"{i},=SUM(A1:A20000)\n" if i <= 200 else f"{i},\n" for i in range(1, 20001)))
# 2k cumulative chain: B_i = B_{i-1} + A_i (dependency re-eval stress)
chain = write("chain2k.csv", "1,=A1\n" + "".join(
    f"{i},=B{r-1}+A{r}\n" for r, i in enumerate(range(2, 2001), start=2)))
# 10k cleanup formulas
cleanup = write("cleanup10k.csv", "name,phone,amt,clean,phone91,amt_num\n" + "".join(
    f"  aarav   MEHTA {i},98765{i % 100000:05d},\"Rs. {i % 900 + 100},000\","
    f"=TITLECASE(A{r}),=NORMALIZEPHONE(B{r}),=CURRENCY(C{r})\n"
    for r, i in enumerate(range(1, 10001), start=2)))
# Row-local formula rows at scale: id,qty,name,total(=A*B), header + N rows
def rowlocal(n):
    return write(f"rowlocal{n}.csv", "id,qty,name,total\n" + "".join(
        f"{i},{i % 89 + 1},item{i % 1000},=A{r}*B{r}\n"
        for r, i in enumerate(range(1, n + 1), start=2)))
rowlocal100k = rowlocal(100000)
rowlocal1m = rowlocal(1000000)
xlsx_out = os.path.join(DIR, "out.xlsx")

WORKLOADS = [
    ("startup (no args)", [], 15),
    ("demo", ["demo"], RUNS),
    ("csv load+export 20k x 5", ["eval", plain], RUNS),
    ("formula rows 10k (2/row)", ["eval", formulas], RUNS),
    ("range SUM(A1:A20000) x200", ["eval", range_csv], RUNS),
    ("cumulative chain 2k", ["eval", chain], RUNS),
    ("cleanup formulas 10k x 3", ["eval", cleanup], RUNS),
    ("xlsx export 10k formula rows", ["export-xlsx", formulas, xlsx_out], RUNS),
    ("row-local eval 100k", ["eval", rowlocal100k], RUNS),
    ("row-local eval 1M", ["eval", rowlocal1m], RUNS),
]

def run_once(args):
    """Fork/exec, capture stdout to a file, return (ms, rss_kb, (bytes, sha12)).
    Output is hashed in chunks and the parent trims its heap before
    forking: ru_maxrss includes the pre-exec fork footprint, so a
    parent holding the last 26MB output would inflate every child."""
    gc.collect()
    try:
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except Exception:
        pass
    out_path = os.path.join(DIR, "stdout.bin")
    t0 = time.perf_counter()
    pid = os.fork()
    if pid == 0:
        fd = os.open(out_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC)
        os.dup2(fd, 1)
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, 2)
        os.execv(BIN, [BIN] + args)
    _, status, ru = os.wait4(pid, 0)
    ms = (time.perf_counter() - t0) * 1000
    assert os.WIFEXITED(status) and os.WEXITSTATUS(status) == 0, (args, status)
    target = xlsx_out if args and args[0] == "export-xlsx" else out_path
    h = hashlib.sha256()
    total = 0
    with open(target, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
            total += len(chunk)
    return ms, ru.ru_maxrss, (total, h.hexdigest()[:12])

results = {"binary": BIN, "binary_bytes": os.path.getsize(BIN), "workloads": {}}
print(f"binary {BIN}  {os.path.getsize(BIN)} bytes")
print(f"{'workload':34} {'median ms':>10} {'min ms':>9} {'peak RSS MB':>12} {'out B':>9}  sha256[:12]")
for name, args, runs in WORKLOADS:
    run_once(args)  # warmup
    times, rss, out = [], 0, (0, "")
    for _ in range(runs):
        ms, kb, out = run_once(args)
        times.append(ms)
        rss = max(rss, kb)
    med = statistics.median(times)
    digest = out[1]
    results["workloads"][name] = {
        "median_ms": round(med, 2), "min_ms": round(min(times), 2),
        "runs": runs, "peak_rss_mb": round(rss / 1024, 1),
        "out_bytes": out[0], "sha256_12": digest}
    print(f"{name:34} {med:10.2f} {min(times):9.2f} {rss/1024:12.1f} {out[0]:9}  {digest}")
print(json.dumps(results))
