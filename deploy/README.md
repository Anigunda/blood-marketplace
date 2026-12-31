# Hosting BloodFlow (Raspberry Pi · Mac Mini · Hosted Linux VM)

Total footprint: **~2 MB on disk** (`bloodflow` + `bloodframe` + `bloodsheet`), **2–20 MB RAM**, zero Docker / Node / Python / database required.

---

## 1. Raspberry Pi or Hosted Linux VM (`systemd`)

On the Pi (ARM64 Linux) or Linux VPS (x86_64 / ARM64):

```bash
# Build native binaries on target Linux machine:
make build

# Install + generate secure token + start systemd service:
sudo sh deploy/install-linux.sh
```

* Service: `sudo systemctl status bloodflow` · Logs: `journalctl -u bloodflow -f`
* Config & token: `/etc/bloodflow.env` (`0640 root:bloodflow`)
* Data & workflows: `/opt/bloodflow/data/`
* **HTTPS on a Cloud VPS:** install Caddy, copy `deploy/Caddyfile.example` → `/etc/caddy/Caddyfile`, add `BLOODFLOW_ALLOWED_HOSTS=flow.yourdomain.com` to `/etc/bloodflow.env`, and `sudo systemctl restart bloodflow caddy`.
* **Private remote access without opening ports:** install [Tailscale](https://tailscale.com) on the Pi/Mac Mini and open `http://<tailscale-ip>:5678/#token=<TOKEN>`.

---

## 2. Mac Mini / macOS (`launchd`, zero sudo)

```bash
make build
sh deploy/install-macos.sh
```

* Auto-starts on boot/login via `~/Library/LaunchAgents/local.bloodflow.plist`
* Config & token: `~/.bloodflow/env` (`0600`)
* Logs: `tail -f ~/.bloodflow/bloodflow.log`

---

## 3. Connect Muse / Claude / OpenCode / Any AI Agent (Built-in `/mcp`)

BloodFlow ships a built-in **Streamable HTTP MCP JSON-RPC 2.0 server** at `POST /mcp` (protected by your Bearer token):

* **Endpoint:** `http://<host>:5678/mcp`
* **Header:** `Authorization: Bearer <TOKEN>`
* **Exposed MCP Tools:**
  * `list_workflows(folder?)` — discovers saved automations, folders, descriptions & permissions
  * `run_workflow(slug, input?)` — executes any saved workflow (e.g. `daily-digest`, `api-health-check`, `edge-10m-bloodframe-to-xlsx`)
  * `get_recent_runs(limit?)` — inspects recent run results

### Trigger any workflow from `cron`, Siri Shortcuts, or CLI
```bash
curl -sf -X POST "http://<host>:5678/api/workflows/<slug>/run" \
  -H "Authorization: Bearer <TOKEN>" \
  -H "Content-Type: application/json" \
  -d '{}'
```
