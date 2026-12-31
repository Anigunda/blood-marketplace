# BloodFlow

Workflow automation in [Blood](https://github.com/anomalyco/blood) — an n8n-inspired, self-hosted, single-binary alternative with effect-typed nodes.

**467 KB binary, ~2.0 MB RSS idle. No Node, no Docker, no database.** Every node declares its permissions (`needs { net }`, `needs { fs }`, `needs { exec }`, `needs { time }`), and the UI shows exactly what a workflow can touch before you run it.

> Blood is early pre-alpha (pinned: **0.0.25**). BloodFlow is an experiment, not production software. Crypto/TLS in Blood are unaudited; HTTP/AI nodes shell out to `curl`.

## Quick start

```sh
# install Blood 0.0.25 + clang 16+ (or Xcode Command Line Tools on macOS)
curl -fsSLO https://github.com/anomalyco/blood/raw/HEAD/tools/install/install.sh && sh install.sh
export PATH="$HOME/.blood/bin:$PATH"

blood build --release --opt z --lto full bloodflow.main -o bloodflow && strip bloodflow
# max speed instead of min size: --opt 3 (~703 KB, ~0.1 ms faster CLI, same API latency)

./bloodflow serve 5678        # prints authenticated URL: http://127.0.0.1:5678/#token=<hex>
# or set BLOODFLOW_TOKEN=my-secret; use --no-auth only on isolated local setups

./bloodflow run templates/lead-enrichment.json
./bloodflow validate templates/api-to-csv.json
./bloodflow nodes

# encrypted credential vault (AES-256-CBC + PBKDF2-SHA256 via system openssl)
export BLOODFLOW_VAULT_KEY='strong-passphrase'
./bloodflow cred set openai sk-...
./bloodflow cred list
./bloodflow cred rm openai
```

## Security Controls (v0.2.0)

- **API & Webhook Authentication:** `serve` requires `Authorization: Bearer <token>` on `/api/*` and `/webhook/*` (`BLOODFLOW_TOKEN` or a random 128-bit hex token printed at startup). The UI captures `#token=` from the URL hash into `sessionStorage`. CORS wildcard is removed, `Host` header is restricted to loopback, and `POST` routes require `Content-Type: application/json` (1 MB payload cap).
- **Opt-In Process Execution:** `code` (`language:"shell"`) and `mcp` nodes are disabled by default. Set `BLOODFLOW_ALLOW_EXEC=1` only when executing trusted workflows. Shell commands never interpolate `${...}` into the command string — input JSON and vars are passed safely as positional arguments `$1` and `$2`.
- **SSRF & Secret Protection (`http` / `ai`):** Non-`http(s)` schemes and loopback/private/link-local/metadata hosts are blocked by default (override with `BLOODFLOW_ALLOW_PRIVATE_NET=1`). `curl` restricts `--proto` and `--proto-redir` to `http,https`, caps redirects at 3, passes headers via a `0600` temporary config file scrubbed immediately after execution, and strips URL query parameters from logs.
- **File Node Jailing:** `file` reads and writes are strictly jailed inside `BLOODFLOW_DATA_DIR` (default `data/`), rejecting absolute paths and `..` traversal.
- **Strict Workflow Validation:** Unknown top-level/node/edge keys (including `"connections"` instead of `"edges"` or `"parameters"` instead of `"params"`) fail fast with actionable error hints. JSON parser recursion is capped at depth 128.
- **Encrypted Credentials Vault:** Credentials are stored encrypted in `data/credentials.enc` using `openssl enc -aes-256-cbc -pbkdf2 -iter 100000` with `BLOODFLOW_VAULT_KEY` (never Blood's unaudited pre-alpha crypto). Environment lookups are restricted to `BLOODFLOW_CRED_*`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, and `GEMINI_API_KEY`.

## Nodes (16)

| Node | Permissions | What it does |
|---|---|---|
| webhook | net | Trigger with payload; also `POST /webhook/<name>` (auto-runs `data/webhooks/<name>.json` if present) |
| schedule | time | Cron trigger metadata (`params.cron`); run via system cron/launchd/systemd timer |
| http | net | Any method, headers, JSON body, credential bearer token (SSRF-guarded via `curl`) |
| if | — | Branch on field/operator/value (`true`/`false` ports) |
| switch | — | Branch on field value (port = value) |
| set | — | Set fields with `${field}` / `${vars.x}` substitution |
| code | exec | Pure expression, or `language:"shell"` command (requires `BLOODFLOW_ALLOW_EXEC=1`) |
| filter | — | Keep items matching condition |
| sort | — | Sort items by field, asc/desc (`params.descending`) |
| limit | — | First N items |
| splitmerge | — | Split array field / merge objects |
| file | fs | Read/write JSON, CSV, text (jailed to `BLOODFLOW_DATA_DIR`, default `data/`) |
| transform | — | csvToJson, jsonToCsv, pick fields |
| delay | time | Wait ms/seconds |
| ai | net | OpenAI-compatible chat, BYOK (`OPENAI_API_KEY` env or encrypted vault) |
| mcp | exec, net | Stdio MCP server `tools/call` (requires `BLOODFLOW_ALLOW_EXEC=1`) |

Engine: DAG topological execution, branching, merge inputs, error ports (`"port":"error"`), `retries` with backoff, `continueOnError`, execution history in `data/executions.jsonl`, workflow `vars`, credentials from env allowlist or encrypted `data/credentials.enc` (never commit vault files).

## API

- `GET /` — canvas UI (drag/connect, config, permissions, run, logs, import/export, templates)
- `GET /api/health` — unauthenticated liveness check
- `GET /api/nodes`, `GET /api/templates`, `GET /api/executions` — require `Authorization: Bearer <token>`
- `POST /api/run` — `{workflow:{...}}` or bare workflow JSON (strictly validated)
- `POST /webhook/<name>` — trigger with JSON payload (optionally executes `data/webhooks/<name>.json`)

## Templates

Lead enrichment · API to CSV · HTTP health check · AI summarize (BYOK) · Data cleanup — in `templates/`, also served at `/api/templates`.

## Speed & memory

Original Linux x86-64 baseline (see root `BENCHMARKS.md` for independent reproduction numbers and methodology):

| Metric | Baseline (`--opt z`) | Notes |
|---|---|---|
| Binary size | ~467 KB (pre-v0.2.0) | Rebuild with `--opt z --lto full` + `strip` |
| Workflow CLI (lead / cleanup) | ~1.4 ms / ~1.3 ms | Direct append history, no fsync |
| `POST /api/run` (local loopback) | <1 ms | Single-threaded blocking TCP server with 10s timeouts |
| Server RSS idle / under load | ~2.0–2.4 MB | Reused read buffer, direct str writes |

HTTP/AI nodes shell out to `curl` intentionally: native HTTPS would need TLS, and Blood's crypto/TLS is unaudited pre-alpha, so `curl` stays the safer transport.

## Tests

```sh
blood check
blood test                  # unit tests (JSON depth/strictness, engine, validation, CSV, runner security)
sh tests/integration.sh     # offline-safe CLI + local mock HTTP + auth + SSRF + traversal integration tests
```

## Architecture

- `json.blood` — dynamic JSON value, depth-bounded strict parser, serializer, path access
- `engine.blood` — workflow model, strict key validation, topo sort, pure nodes, permissions
- `runner.blood` — IO nodes (hardened http/ai via curl, jailed file, delay, gated mcp/shell), execution, retry, history, encrypted vault
- `main.blood` — CLI (`serve`, `run`, `validate`, `nodes`, `cred`) + cross-platform Linux/macOS TCP server + Bearer auth & REST routing
- `ui/index.html` — single-file canvas UI, embedded into the binary via `ui.blood`
- `templates/*.json` — sample workflows, embedded via `ui.blood`

Regenerate embedded UI/templates after editing: `python3 scripts/embed.py`

## Limitations

- Single-threaded HTTP server, loopback-only (`127.0.0.1`), single bearer token (no multi-user RBAC)
- File/history writes are not fsynced (speed over crash durability)
- Schedule node is trigger metadata; use system cron / macOS `launchd` / systemd timer to invoke `bloodflow run`
- `code` (`language:"shell"`) and `mcp` run as your local OS user when `BLOODFLOW_ALLOW_EXEC=1` is enabled (not OS-container sandboxed)
- Blood pre-alpha: pin **0.0.25**, expect breaking changes

MIT licensed. Not affiliated with n8n or Anomaly.
