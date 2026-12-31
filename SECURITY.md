# Security Policy & Threat Model — Blood Trio

## Scope & Pre-Alpha Disclosure

Blood Trio (`bloodflow`, `bloodsheet`, `bloodframe`) is built on **Blood v0.0.25**, an early pre-alpha systems language whose built-in crypto and TLS libraries are unaudited.

To avoid relying on unaudited cryptography:
- **HTTPS / TLS** in BloodFlow (`http` and `ai` nodes) delegates to system `curl` with `--proto =http,https --proto-redir =http,https --max-redirs 3`.
- **At-Rest Credential Encryption** in BloodFlow (`data/credentials.enc`) delegates to system `openssl enc -aes-256-cbc -pbkdf2 -iter 100000 -salt` keyed from `BLOODFLOW_VAULT_KEY`.

These tools are designed for **trusted single-user local workstations (`127.0.0.1`)**. Do not expose them directly to untrusted networks or multi-tenant environments without an authenticating reverse proxy and OS-level sandboxing.

## Implemented Controls (v0.2.0)

### 1. HTTP Server Hardening (`bloodflow` & `bloodsheet`)
- **Loopback Binding Only:** Servers bind exclusively to `127.0.0.1`.
- **Bearer Token Auth:** Enabled by default on all `/api/*` (except `/api/health`) and `/webhook/*` routes. Reads `BLOODFLOW_TOKEN` / `BLOODSHEET_TOKEN` or generates a 128-bit random hex token from `/dev/urandom` printed in the startup URL (`http://127.0.0.1:<port>/#token=<hex>`). Opt out only for isolated local development with `--no-auth`.
- **CORS & Host Validation:** `Access-Control-Allow-Origin: *` is removed. Requests with non-loopback `Host` headers are rejected with `403` (DNS rebinding defense).
- **Content-Type & Payload Bounds:** `POST` endpoints require `Content-Type: application/json` (`415` otherwise) and enforce a 1 MB body limit (`413`).
- **Socket Timeouts & Headers:** 10-second `SO_RCVTIMEO` / `SO_SNDTIMEO` prevent slowloris socket exhaustion on the single-threaded accept loop. Responses set `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, and `Content-Security-Policy`.

### 2. Execution & Injection Defenses (`bloodflow`)
- **Opt-In Process Execution:** `code` (`language:"shell"`) and `mcp` nodes fail closed unless `BLOODFLOW_ALLOW_EXEC=1` is set.
- **No Shell Interpolation:** Shell commands never substitute `${...}` into command strings; input JSON and workflow vars are passed as positional parameters `$1` and `$2`.
- **Safe `mcp` Invocation:** Request JSON is staged in a temp file and piped to `exec "$@"` without passing user parameters through a shell parser. `mcp` declares `["exec", "net"]` permissions.
- **SSRF Defense:** `http` and `ai` nodes validate URLs before invoking `curl`, blocking non-`http(s)` schemes and loopback/private/link-local/metadata IP ranges (`127.0.0.0/8`, `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`, `169.254.0.0/16`, `localhost`, `::1`, `fc00::/7`, `fe80::/10`) unless `BLOODFLOW_ALLOW_PRIVATE_NET=1` is explicitly set.
- **Secret Hygiene:** HTTP headers (including `Authorization`) are written to a `0600` temporary `curl -K` config file that is scrubbed and deleted immediately after execution (never exposed in `/proc/<pid>/cmdline` or `ps`). Logged URLs strip query strings.
- **File Jailing:** `file` node paths must stay strictly inside `BLOODFLOW_DATA_DIR` (default `data/`), blocking absolute paths and `..` traversal.
- **Env Allowlist:** Credential lookups from environment variables are restricted to `BLOODFLOW_CRED_*`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, and `GEMINI_API_KEY`.

### 3. Parser, Regex, and Resource Bounds (All 3 Tools)
- **JSON & Formula Depth Caps:** Maximum nesting depth of 128 prevents stack-overflow (`SIGSEGV`) crashes.
- **Strict Workflow Schema Validation (`bloodflow`):** Rejects unknown top-level/node/edge keys (catching typos such as `"connections"` instead of `"edges"` or `"parameters"` instead of `"params"`).
- **ReDoS Budget (`bloodsheet`):** Regex matching enforces a 50,000-step budget.
- **Numeric Exponent & Grid Caps (`bloodframe`):** `fast_parse_num` rejects exponents `> 308` in O(1), and `from-sheet` caps workbook grids at 20,000,000 cells.
- **UI Sanitization:** BloodFlow escapes status/source text in the DOM; BloodSheet validates `style.fill`/`style.color` against a strict hex allowlist (`safeColor()`).

## Residual Risks

- When `BLOODFLOW_ALLOW_EXEC=1` is enabled, `code` (`language:"shell"`) and `mcp` run as your OS user without OS-level container/seatbelt isolation. Only enable for workflows you authored or audited.
- DNS-rebinded public domains resolving to private IPs at `curl` resolution time are not intercepted in-process (use egress firewalling if running untrusted URLs).
- Servers are single-threaded blocking TCP servers; do not expose them to concurrent untrusted traffic.
