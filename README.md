# Blood Marketplace

A curated collection of **ultra-lightweight, single-binary native developer & data tools** written in [Blood](https://github.com/anomalyco/blood) (`v0.0.25`, MIT, zero GC, effect-typed `needs {}`).

All three flagship tools combined are **~2.1 MB on disk**, run in **2–20 MB RAM**, process **10M-row datasets**, and require **zero Docker, zero Node.js, zero Python, and zero database** at runtime — running effortlessly on macOS, Linux servers, and `< 1 GB` edge hardware like Raspberry Pi.

---

## Marketplace Catalog

| App | Replaces | Footprint | Highlights |
| :--- | :--- | ---: | :--- |
| [**BloodFlow**](bloodflow/README.md) | n8n / local workflow studio | **719 KB** | Visual Zinc & Crimson node editor, Home + Folders + Settings workspace, 10M-row streaming ETL (`< 19 MB` RSS), native `bloodframe`/`bloodsheet`/smart-home nodes, 1-call `/api/workflows/<slug>/run`, built-in Streamable HTTP `/mcp` server |
| [**BloodSheet**](bloodsheet/README.md) | Excel / web spreadsheets | **911 KB** | Virtual infinite grid (up to 10.48M rows, zero pagination), 10M-row streaming CSV formulas (`~3.1 MB` RSS), Excel Copy/Cut/Paste + relative formula shifting, live SVG charts with inline editable range, native `.xlsx` export |
| [**BloodFrame**](bloodframe/README.md) | pandas / Polars CLI | **488 KB** | Constant-memory streaming `head`, `tail`, `count`, `schema`, `filter`, `select`, `clean`, `dropna`, `dedupe`, `groupby` (`16.39M rows/s` on 10M-row `groupby`), Unix `stdin` piping into `bloodsheet eval -` |

> **More Blood apps coming soon** — this monorepo is structured as a home for all native Blood utilities under one roof.

---

## Install (Quickest Path)

### Option 1: macOS Desktop Apps (`.dmg` — Zero Terminal Required)
Download the latest Apple Silicon (`arm64`) drag-and-drop installers from [**GitHub Releases**](https://github.com/Anigunda/blood-marketplace/releases/latest):

* **`BloodFlow-v0.4.0-macos-arm64.dmg`** — native `BloodFlow.app` (bundles `bloodflow` + `bloodframe` + `bloodsheet` inside the app!)
* **`BloodSheet-v0.4.0-macos-arm64.dmg`** — native `BloodSheet.app`

Drag into `/Applications` and double-click to launch. Each app spins up its embedded native binary on `127.0.0.1` with a fresh per-session CSPRNG token and cleanly terminates on quit.

> **macOS Gatekeeper note:** Because these showcase builds are ad-hoc signed (no paid Apple Developer notarization), run once after dragging to `/Applications`:
> ```sh
> xattr -cr /Applications/BloodFlow.app /Applications/BloodSheet.app
> ```

### Option 2: 1-Line CLI Installer (macOS Apple Silicon — SHA-256 Verified)
Installs `bloodflow`, `bloodsheet`, and `bloodframe` into `~/.local/bin`:

```sh
curl -fsSL https://raw.githubusercontent.com/Anigunda/blood-marketplace/main/install.sh | sh
```

Install a single tool instead:
```sh
curl -fsSL https://raw.githubusercontent.com/Anigunda/blood-marketplace/main/install.sh | sh -s -- bloodframe
```

### Option 3: Build from Source (macOS & Linux — x86_64 / ARM64 / Raspberry Pi)
```sh
# 1. Install Blood 0.0.25 compiler + clang
curl -fsSLO https://github.com/anomalyco/blood/raw/HEAD/tools/install/install.sh && sh install.sh
export PATH="$HOME/.blood/bin:$PATH"

# 2. Clone & verify everything (102 Blood unit tests + UI JS + integration + security suites)
git clone https://github.com/Anigunda/blood-marketplace.git
cd blood-marketplace
make verify

# 3. Install CLI binaries into ~/.local/bin (or build macOS .dmg apps via 'make macos-apps')
make install
```

---

## Run Locally

```sh
# Visual workflow automation studio (prints loopback URL with Bearer token)
bloodflow serve 5678 --open

# Modern spreadsheet studio with 10M-row streaming CSV engine
bloodsheet serve 5679 --open

# Blazing-fast streaming DataFrame CLI piped straight into BloodSheet
bloodframe clean bloodframe/demo/messy.csv | bloodsheet eval - | head -n 5
```

### Self-Host on Raspberry Pi, Mac Mini, or Linux VPS
See [**deploy/README.md**](deploy/README.md) for 1-command `systemd` (Pi/VPS), `launchd` (Mac Mini), Caddy HTTPS, and built-in **Streamable HTTP `/mcp`** AI agent integration (`list_workflows`, `run_workflow`, `get_recent_runs`).

---

## Verified Benchmarks & Security

* **10M-row streaming benchmarks:** See [**BENCHMARKS.md**](BENCHMARKS.md) (`make stress-10m`, `make stress-bloodflow`).
* **Security model:** Loopback-by-default binding, fail-closed CSPRNG Bearer auth, `--no-auth` refused on non-loopback hosts, strict SSRF protection, symlink-safe `data/` file jailing, shell/MCP execution disabled by default (`BLOODFLOW_ALLOW_EXEC`), and encrypted AES-256-CBC + PBKDF2 credential vault. See [**SECURITY.md**](SECURITY.md).

> **Pre-alpha toolchain note:** Blood `0.0.25` is pre-alpha; BloodFlow delegates TLS (`curl` / `openssl s_client`) and AES-256-CBC vault crypto (`openssl`) to system libraries rather than pre-alpha language crypto.

---

## Repository Layout

```text
.
├── bloodflow/               # Visual workflow engine + streaming ETL + /mcp server
├── bloodsheet/              # Infinite-grid spreadsheet + 10M CSV evaluator + XLSX writer
├── bloodframe/              # Columnar streaming DataFrame CLI
├── macos-apps/              # Native Swift WKWebView .app + .dmg packager
├── deploy/                  # Raspberry Pi (systemd), Linux VPS (Caddy), macOS (launchd)
├── scripts/                 # Benchmarks, 10M stress suites, security edge tests, demos
├── docs/                    # Setup guides
├── .github/workflows/       # CI + multi-platform GitHub Release automation
├── install.sh               # Checksum-verified 1-line CLI installer
├── Makefile                 # verify / build / test / macos-apps / install / stress
├── BENCHMARKS.md            # Reproducible benchmark methodology & results
└── SECURITY.md              # Threat model & invariants
```

MIT Licensed. Not affiliated with n8n, Microsoft, Pandas, Polars, or Anomaly.
