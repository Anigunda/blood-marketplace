#!/usr/bin/env python3
"""Median-of-many benchmark: binary size, startup, workflow latency,
server RSS idle/load, API health/UI/run latency. Localhost only."""
import os, socket, statistics, subprocess, time

os.chdir(os.path.join(os.path.dirname(__file__), ".."))

def bench(cmd, n=21):
    ts = []
    for _ in range(n):
        t = time.perf_counter()
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
        ts.append((time.perf_counter() - t) * 1000)
    return round(statistics.median(ts), 2), round(min(ts), 2)

print("size_bytes", os.path.getsize("bloodflow"))
print("startup_nodes_ms median/min", bench(["./bloodflow", "nodes"]))
print("workflow_lead_ms median/min", bench(["./bloodflow", "run", "templates/lead-enrichment.json"]))
print("workflow_cleanup_ms median/min", bench(["./bloodflow", "run", "templates/data-cleanup.json"]))

p = subprocess.Popen(["./bloodflow", "serve", "15681"],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
time.sleep(0.5)
def rss_kb():
    for line in open(f"/proc/{p.pid}/status"):
        if line.startswith("VmRSS"):
            return int(line.split()[1])
print("rss_idle_kb", rss_kb())

def raw(req):
    s = socket.create_connection(("127.0.0.1", 15681))
    s.sendall(req)
    data = b""
    while True:
        chunk = s.recv(65536)
        if not chunk:
            break
        data += chunk
    s.close()
    return data

for name, req in [("health", b"GET /api/health HTTP/1.1\r\nHost: x\r\n\r\n"),
                  ("ui", b"GET / HTTP/1.1\r\nHost: x\r\n\r\n"),
                  ("nodes_api", b"GET /api/nodes HTTP/1.1\r\nHost: x\r\n\r\n")]:
    ts, size = [], 0
    for _ in range(51):
        t = time.perf_counter(); data = raw(req); ts.append((time.perf_counter() - t) * 1000); size = len(data)
    print(name, "bytes", size, "ms median/min", round(statistics.median(ts), 3), round(min(ts), 3))

wf = open("templates/data-cleanup.json", "rb").read()
req = (b"POST /api/run HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\nContent-Length: "
       + str(len(wf)).encode() + b"\r\n\r\n" + wf)
ts = []
for _ in range(51):
    t = time.perf_counter(); raw(req); ts.append((time.perf_counter() - t) * 1000)
print("api_run_cleanup_ms median/min", round(statistics.median(ts), 3), round(min(ts), 3))
print("rss_load_kb", rss_kb())
p.terminate(); p.wait()
