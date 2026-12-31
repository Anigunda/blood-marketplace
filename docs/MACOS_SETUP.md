# Running Blood Trio Locally on macOS (Apple Silicon & Intel)

> **Important:** Any prebuilt binaries originally included in `blood-trio.zip` are Linux x86-64 ELFs and will not execute on macOS. You must compile native macOS Mach-O binaries from source using the Blood `0.0.25` compiler (takes ~15–30 seconds total).

## 1. Prerequisites

```sh
# 1. Xcode Command Line Tools (provides clang, strip, make)
xcode-select --install

# 2. Install Blood 0.0.25
curl -fsSLO https://github.com/anomalyco/blood/raw/HEAD/tools/install/install.sh
sh install.sh
export PATH="$HOME/.blood/bin:$PATH"

# Verify tools
blood --version    # should show 0.0.25
clang --version
openssl version    # macOS LibreSSL/OpenSSL (used by BloodFlow vault)
```

*(Tip: add `export PATH="$HOME/.blood/bin:$PATH"` to `~/.zshrc` so it persists in new Terminal windows.)*

## 2. Check, Test, and Build All 3 Native macOS Binaries

From the root of the Blood Trio folder:

```sh
make check          # runs `blood check` on bloodflow, bloodsheet, bloodframe
make test           # runs unit tests + BloodSheet UI JS tests (requires node)
make build          # compiles & strips native macOS binaries for all 3 projects
make integration    # runs all 3 end-to-end integration test suites
make security-test  # runs cross-project security & edge-case verification
```

Or install all three into `~/.local/bin` in one step:

```sh
sh install.sh --from-source
export PATH="$HOME/.local/bin:$PATH"
```

## 3. Running All 3 Tools Locally

### Terminal 1 — BloodFlow (Workflow Automation, port 5678)

```sh
cd bloodflow
./bloodflow serve 5678
```

BloodFlow prints an authenticated URL such as:
```text
BloodFlow serving http://127.0.0.1:5678/#token=<32-hex-chars>
```
Open that exact URL in Safari or Chrome — the UI stores the token in `sessionStorage` and sends `Authorization: Bearer <token>` automatically.

Optional flags/env vars:
- Fixed token: `BLOODFLOW_TOKEN=dev-secret ./bloodflow serve 5678`
- Encrypted credentials vault:
  ```sh
  export BLOODFLOW_VAULT_KEY="choose-a-strong-passphrase"
  ./bloodflow cred set openai sk-...
  ./bloodflow cred list
  ```
- Enable `code` (`language:"shell"`) and `mcp` nodes (disabled by default):
  ```sh
  BLOODFLOW_ALLOW_EXEC=1 ./bloodflow serve 5678
  ```
- Allow calling localhost/private-network URLs from `http` nodes (blocked by default):
  ```sh
  BLOODFLOW_ALLOW_PRIVATE_NET=1 ./bloodflow serve 5678
  ```
- CLI workflow run: `./bloodflow run templates/lead-enrichment.json`

### Terminal 2 — BloodSheet (Spreadsheet + India Cleanup, port 5679)

```sh
cd bloodsheet
./bloodsheet serve 5679
```

Open the printed URL `http://127.0.0.1:5679/#token=<32-hex-chars>` in your browser.

CLI examples (works on 1M+ row CSVs in ~10.5 MB RAM):
```sh
./bloodsheet demo
./bloodsheet eval demo/clean-demo.csv
./bloodsheet export-xlsx demo/clean-demo.csv /tmp/clean-demo.xlsx
open /tmp/clean-demo.xlsx
```

### Terminal 3 — BloodFrame (DataFrame CLI + BloodSheet Bridge)

```sh
cd bloodframe
./bloodframe demo
./bloodframe schema demo/messy.csv
./bloodframe run demo/messy.csv "clean | dedupe | groupby city sum amount | sort amount_sum desc"

# Bridge BloodFrame <-> BloodSheet
./bloodframe to-sheet demo/messy.csv /tmp/messy-sheet.csv /tmp/workbook.json
./bloodframe from-sheet /tmp/workbook.json Data
```

### End-to-End 3-Tool Demo & Local Benchmarks

```sh
sh scripts/demo.sh       # runs BloodFrame -> BloodSheet -> BloodFlow together
make bench               # compiles scripts/rss_timer.c and benchmarks 100k rows on your Mac
```
