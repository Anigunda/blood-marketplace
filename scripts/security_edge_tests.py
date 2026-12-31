#!/usr/bin/env python3
"""Cross-project security & edge-case verification suite for Blood Trio v0.2.0.

Run after `make build` on macOS or Linux:
    python3 scripts/security_edge_tests.py
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FL = os.path.join(ROOT, "bloodflow", "bloodflow")
BS = os.path.join(ROOT, "bloodsheet", "bloodsheet")
BF = os.path.join(ROOT, "bloodframe", "bloodframe")


def http_req(url, method="GET", headers=None, body=None):
    data = body.encode("utf-8") if isinstance(body, str) else body
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def wait_health(port):
    for _ in range(30):
        try:
            code, _ = http_req(f"http://127.0.0.1:{port}/api/health")
            if code == 200:
                return
        except Exception:
            time.sleep(0.1)
    raise RuntimeError(f"server on port {port} did not become healthy")


def test_bloodflow(tmp):
    print("[BloodFlow] testing strict JSON, depth limit, SSRF, traversal, exec gate, auth...")
    # 1. Typo trap ("connections" instead of "edges") must fail fast.
    bad_wf = os.path.join(tmp, "typo.json")
    with open(bad_wf, "w") as f:
        json.dump({"name": "x", "nodes": [{"id": "a", "type": "set"}], "connections": []}, f)
    p = subprocess.run([FL, "validate", bad_wf], capture_output=True, text=True)
    assert p.returncode != 0 and "edges" in (p.stdout + p.stderr), p.stdout + p.stderr

    # 2. Deeply nested JSON must not SIGSEGV.
    deep_wf = os.path.join(tmp, "deep.json")
    with open(deep_wf, "w") as f:
        f.write("[" * 500 + "]" * 500)
    p = subprocess.run([FL, "validate", deep_wf], capture_output=True, text=True)
    assert p.returncode > 0, f"expected clean non-zero exit, got {p.returncode}"

    # 3. Shell code node disabled by default.
    shell_wf = os.path.join(tmp, "shell.json")
    with open(shell_wf, "w") as f:
        json.dump({
            "name": "sh",
            "nodes": [{"id": "s", "type": "code", "params": {"language": "shell", "code": "echo hi"}}],
            "edges": [],
        }, f)
    env = dict(os.environ)
    env.pop("BLOODFLOW_ALLOW_EXEC", None)
    env["BLOODFLOW_DATA_DIR"] = os.path.join(tmp, "bf-data")
    os.makedirs(env["BLOODFLOW_DATA_DIR"], exist_ok=True)
    p = subprocess.run([FL, "run", shell_wf], capture_output=True, text=True, env=env)
    assert "BLOODFLOW_ALLOW_EXEC" in (p.stdout + p.stderr), p.stdout + p.stderr

    # 4. Path traversal in file node must be blocked.
    trav_wf = os.path.join(tmp, "trav.json")
    with open(trav_wf, "w") as f:
        json.dump({
            "name": "trav",
            "nodes": [{"id": "f", "type": "file", "params": {"action": "read", "path": "../../etc/passwd"}}],
            "edges": [],
        }, f)
    p = subprocess.run([FL, "run", trav_wf], capture_output=True, text=True)
    assert "root:" not in p.stdout, "path traversal leaked /etc/passwd"
    assert '"ok":false' in p.stdout or p.returncode != 0, p.stdout

    # 5. SSRF to metadata IP blocked by default.
    ssrf_wf = os.path.join(tmp, "ssrf.json")
    with open(ssrf_wf, "w") as f:
        json.dump({
            "name": "ssrf",
            "nodes": [{"id": "h", "type": "http", "params": {"url": "http://169.254.169.254/latest/meta-data/"}}],
            "edges": [],
        }, f)
    env.pop("BLOODFLOW_ALLOW_PRIVATE_NET", None)
    p = subprocess.run([FL, "run", ssrf_wf], capture_output=True, text=True, env=env)
    assert "blocked" in (p.stdout + p.stderr).lower(), p.stdout + p.stderr

    # 6. Server auth + Content-Type + Host check.
    port = 15878
    env["BLOODFLOW_TOKEN"] = "sec-bf-token"
    srv = subprocess.Popen([FL, "serve", str(port)], cwd=os.path.join(ROOT, "bloodflow"), env=env,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        wait_health(port)
        assert http_req(f"http://127.0.0.1:{port}/api/nodes")[0] == 401
        assert http_req(f"http://127.0.0.1:{port}/api/nodes",
                        headers={"Authorization": "Bearer sec-bf-token"})[0] == 200
        assert http_req(f"http://127.0.0.1:{port}/api/run", method="POST",
                        headers={"Authorization": "Bearer sec-bf-token", "Content-Type": "text/plain"},
                        body="{}")[0] == 415
        # Preflightless CSRF Content-Type bypass and cross-site Origin/Sec-Fetch-Site must be blocked.
        assert http_req(f"http://127.0.0.1:{port}/api/run", method="POST",
                        headers={"Authorization": "Bearer sec-bf-token", "Content-Type": "text/plain; application/json"},
                        body="{}")[0] == 415
        assert http_req(f"http://127.0.0.1:{port}/api/run", method="POST",
                        headers={"Authorization": "Bearer sec-bf-token", "Content-Type": "application/json", "Origin": "https://evil.example"},
                        body="{}")[0] == 403
        assert http_req(f"http://127.0.0.1:{port}/api/run", method="POST",
                        headers={"Authorization": "Bearer sec-bf-token", "Content-Type": "application/json", "Sec-Fetch-Site": "cross-site"},
                        body="{}")[0] == 403
        assert http_req(f"http://127.0.0.1:{port}/api/health",
                        headers={"Host": "evil.example"})[0] == 403
        # Query string on webhook must work cleanly.
        code_wh, _ = http_req(f"http://127.0.0.1:{port}/webhook/demo?event=push", method="POST",
                              headers={"Authorization": "Bearer sec-bf-token", "Content-Type": "application/json"},
                              body='{"ok":true}')
        assert code_wh == 200, f"webhook with query failed: {code_wh}"
        # Saved workflow CRUD persistence.
        sample_wf = json.dumps({"name": "saved-test", "nodes": [{"id": "a", "type": "set", "params": {"fields": {"k": "v"}}}], "edges": []})
        assert http_req(f"http://127.0.0.1:{port}/api/workflows/saved-test", method="POST",
                        headers={"Authorization": "Bearer sec-bf-token", "Content-Type": "application/json"},
                        body=sample_wf)[0] == 200
        c_list, b_list = http_req(f"http://127.0.0.1:{port}/api/workflows",
                                  headers={"Authorization": "Bearer sec-bf-token"})
        assert c_list == 200 and b"saved-test" in b_list
        assert http_req(f"http://127.0.0.1:{port}/api/workflows/saved-test",
                        headers={"Authorization": "Bearer sec-bf-token"})[0] == 200
        assert http_req(f"http://127.0.0.1:{port}/api/workflows/saved-test", method="DELETE",
                        headers={"Authorization": "Bearer sec-bf-token"})[0] == 200
    finally:
        srv.terminate()
        srv.wait(timeout=5)

    # 7. Alternate SSRF notations blocked.
    for bad_url in [
        "http://2130706433/",
        "http://0x7f000001/",
        "http://0177.0.0.1/",
        "http://[::ffff:127.0.0.1]/",
        "http://localhost./",
        "http://a@b@127.0.0.1/",
        "http://100.64.0.1/",
        "http://metadata.google.internal/",
    ]:
        wf_u = os.path.join(tmp, "ssrf_alt.json")
        with open(wf_u, "w") as f:
            json.dump({"name": "u", "nodes": [{"id": "h", "type": "http", "params": {"url": bad_url}}], "edges": []}, f)
        p = subprocess.run([FL, "run", wf_u], capture_output=True, text=True, env=env)
        assert p.returncode != 0 and "blocked" in (p.stdout + p.stderr).lower(), f"SSRF not blocked for {bad_url}: {p.stdout}"

    # 8. Symlink escape & internal state file access blocked in file node.
    bf_data = os.path.join(tmp, "bf_data")
    os.makedirs(bf_data, exist_ok=True)
    os.symlink("/etc/passwd", os.path.join(bf_data, "link.txt"))
    env_data = dict(env, BLOODFLOW_DATA_DIR=bf_data)
    for bad_path in ["data/link.txt", "link.txt", "credentials.enc", "webhooks/evil.json", ".hidden"]:
        wf_f = os.path.join(tmp, "file_bad.json")
        with open(wf_f, "w") as f:
            json.dump({"name": "f", "nodes": [{"id": "f", "type": "file", "params": {"operation": "read", "path": bad_path}}], "edges": []}, f)
        p = subprocess.run([FL, "run", wf_f], capture_output=True, text=True, env=env_data)
        assert p.returncode != 0 and "root:" not in p.stdout, f"file jail bypass on {bad_path}: {p.stdout}"

    # 9. Encrypted vault refuses to wipe on wrong BLOODFLOW_VAULT_KEY.
    env_v1 = dict(env_data, BLOODFLOW_VAULT_KEY="correct-pass-123")
    p = subprocess.run([FL, "cred", "set", "api_key", "secret-val"], capture_output=True, text=True, env=env_v1)
    assert p.returncode == 0, p.stderr
    env_v_bad = dict(env_data, BLOODFLOW_VAULT_KEY="wrong-pass")
    p_bad = subprocess.run([FL, "cred", "set", "other", "x"], capture_output=True, text=True, env=env_v_bad)
    assert p_bad.returncode != 0, "vault should refuse overwrite on wrong key"
    p_list = subprocess.run([FL, "cred", "list"], capture_output=True, text=True, env=env_v1)
    assert p_list.returncode == 0 and "api_key" in p_list.stdout, f"original secret wiped: {p_list.stdout}"
    print("  [BloodFlow] PASS")


def test_bloodsheet(tmp):
    print("[BloodSheet] testing formula depth, REGEXMATCH, FORMATINR, auth, binary XLSX API...")
    csv_path = os.path.join(tmp, "edge.csv")
    deep = "=" + "(" * 200 + "1" + ")" * 200
    with open(csv_path, "w") as f:
        f.write(f"deep,re,inr\n{deep},\"=REGEXMATCH(\"\"abc\"\",\"\"xyz\"\")\",=FORMATINR(99.999)\n")
    p = subprocess.run([BS, "eval", csv_path], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    assert "#PARSE!,FALSE,100" in p.stdout, p.stdout

    port = 15879
    bs_cwd = os.path.join(tmp, "bs_run")
    os.makedirs(bs_cwd, exist_ok=True)
    env = dict(os.environ, BLOODSHEET_TOKEN="sec-bs-token")
    srv = subprocess.Popen([BS, "serve", str(port)], cwd=bs_cwd, env=env,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        wait_health(port)
        assert http_req(f"http://127.0.0.1:{port}/api/workbook")[0] == 401
        # Preflightless CSRF bypass & cross-site Origin must be blocked.
        assert http_req(f"http://127.0.0.1:{port}/api/eval", method="POST",
                        headers={"Authorization": "Bearer sec-bs-token", "Content-Type": "text/plain; application/json"},
                        body='{"sheet":"Budget","formula":"=1+1"}')[0] == 415
        assert http_req(f"http://127.0.0.1:{port}/api/eval", method="POST",
                        headers={"Authorization": "Bearer sec-bs-token", "Content-Type": "application/json", "Origin": "https://evil.example"},
                        body='{"sheet":"Budget","formula":"=1+1"}')[0] == 403
        # Typed JSON numbers returned from /api/eval + huge range + non-finite pow safety.
        c_ev, b_ev = http_req(f"http://127.0.0.1:{port}/api/eval", method="POST",
                              headers={"Authorization": "Bearer sec-bs-token", "Content-Type": "application/json"},
                              body='{"sheet":"Budget","formula":"=SUM(D2:D4)"}')
        assert c_ev == 200 and json.loads(b_ev)["value"] == 4099, b_ev
        c_pow, b_pow = http_req(f"http://127.0.0.1:{port}/api/eval", method="POST",
                                headers={"Authorization": "Bearer sec-bs-token", "Content-Type": "application/json"},
                                body='{"sheet":"Budget","formula":"=10^400"}')
        assert c_pow == 200 and json.loads(b_pow)["value"] == "#NUM!", b_pow
        # Sparse coordinate DoS: single cell at XFD1048576 must serialize & export XLSX in < 1s!
        t0 = time.monotonic()
        sparse_wb = json.dumps({
            "name": "Persisted Q4",
            "sheets": [{"name": "Data", "cells": {
                "A1": {"raw": "42", "style": {"bold": True, "color": "#112233"}},
                "XFD1048576": {"raw": "edge"}
            }}]
        })
        c_sv, b_sv = http_req(f"http://127.0.0.1:{port}/api/workbook", method="POST",
                              headers={"Authorization": "Bearer sec-bs-token", "Content-Type": "application/json"},
                              body=sparse_wb)
        assert c_sv == 200 and time.monotonic() - t0 < 2.0, f"sparse save slow or failed: {c_sv}"
        code, body = http_req(f"http://127.0.0.1:{port}/api/export.xlsx",
                              headers={"Authorization": "Bearer sec-bs-token"})
        assert code == 200 and body.startswith(b"PK") and time.monotonic() - t0 < 2.0, f"bad xlsx response: {code} len={len(body)}"
        xlsx_path = os.path.join(tmp, "api.xlsx")
        with open(xlsx_path, "wb") as f:
            f.write(body)
        with zipfile.ZipFile(xlsx_path) as z:
            assert "xl/workbook.xml" in z.namelist()
    finally:
        srv.terminate()
        srv.wait(timeout=5)

    # Restart BloodSheet server in same dir and confirm workbook, styles, and name persisted!
    srv2 = subprocess.Popen([BS, "serve", str(port)], cwd=bs_cwd, env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        wait_health(port)
        c_ld, b_ld = http_req(f"http://127.0.0.1:{port}/api/workbook",
                              headers={"Authorization": "Bearer sec-bs-token"})
        loaded = json.loads(b_ld)
        assert c_ld == 200 and loaded.get("name") == "Persisted Q4", loaded
        assert loaded["sheets"][0]["cells"]["A1"]["value"] == 42, loaded
        assert loaded["sheets"][0]["cells"]["A1"]["style"]["bold"] is True, loaded
    finally:
        srv2.terminate()
        srv2.wait(timeout=5)
    print("  [BloodSheet] PASS")


def test_bloodframe(tmp):
    print("[BloodFrame] testing exponent cap, invalid dates, dedupe pipes, multi-sheet, grid cap...")
    exp_csv = os.path.join(tmp, "exp.csv")
    with open(exp_csv, "w") as f:
        f.write("amount,date\n1e999999999,31/02/2026\nRs. 1.5L,29/02/2024\n")
    t0 = time.monotonic()
    p = subprocess.run([BF, "clean", exp_csv], capture_output=True, text=True)
    dt = time.monotonic() - t0
    assert p.returncode == 0 and dt < 1.0, f"exponent DoS took {dt:.2f}s"
    assert "150000,2024-02-29" in p.stdout, p.stdout

    pipe_csv = os.path.join(tmp, "pipe.csv")
    with open(pipe_csv, "w") as f:
        f.write('a,b\n"x|y",z\nx,"y|z"\n"x|y",z\n')
    p = subprocess.run([BF, "dedupe", pipe_csv], capture_output=True, text=True)
    assert p.returncode == 0 and len(p.stdout.strip().splitlines()) == 3, p.stdout

    huge_wb = os.path.join(tmp, "huge.json")
    with open(huge_wb, "w") as f:
        json.dump({"sheets": [{"name": "Data", "cells": {"ZZZ9999999": {"raw": "boom"}}}]}, f)
    p = subprocess.run([BF, "from-sheet", huge_wb, "Data"], capture_output=True, text=True)
    assert p.returncode != 0, "expected grid OOM cap to reject ZZZ9999999"

    # Duplicate JSON keys must not crash, BOM must be stripped, invalid agg/join must exit non-zero.
    dup_json = os.path.join(tmp, "dup.json")
    with open(dup_json, "w") as f:
        f.write('[{"a":1,"a":2,"b":3}]')
    p = subprocess.run([BF, "head", dup_json, "5"], capture_output=True, text=True)
    assert p.returncode == 0 and "2" in p.stdout, p.stderr

    bom_csv = os.path.join(tmp, "bom.csv")
    with open(bom_csv, "wb") as f:
        f.write(b"\xef\xbb\xbfcity,amount\nDelhi,500\n")
    p = subprocess.run([BF, "select", bom_csv, "city"], capture_output=True, text=True)
    assert p.returncode == 0 and p.stdout.splitlines()[0] == "city", p.stdout + p.stderr

    p_bad_agg = subprocess.run([BF, "groupby", bom_csv, "city", "summ", "amount"], capture_output=True, text=True)
    assert p_bad_agg.returncode != 0, "invalid groupby agg should fail"
    print("  [BloodFrame] PASS")


def main():
    for b in (FL, BS, BF):
        if not os.path.exists(b):
            print(f"Missing {b}. Run 'make build' first.", file=sys.stderr)
            sys.exit(1)
    with tempfile.TemporaryDirectory() as tmp:
        test_bloodflow(tmp)
        test_bloodsheet(tmp)
        test_bloodframe(tmp)
    print("ALL CROSS-PROJECT SECURITY & EDGE TESTS PASSED")


if __name__ == "__main__":
    main()
