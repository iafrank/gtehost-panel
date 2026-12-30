# GTEHOST — Self-Hosted Game Server Control Panel & Linux Node Agent

A full-stack web control panel and decoupled Linux node agent built with **Django 5**, **Flask**, **Gunicorn**, and **psutil**. Designed to provision, monitor, and automate self-hosted Minecraft server instances on headless Debian Linux infrastructure.

---

## Architecture

```mermaid
flowchart LR
    User["Browser / Admin"] -->|HTTPS via Tailscale| Web["Django 5 + Gunicorn<br/>Control Plane"]
    Web -->|REST API + Bearer Token| Agent["Flask + psutil<br/>Node Agent"]
    Agent -->|Subprocess + Stdin/Stdout| JVM["Managed Server Instances<br/>Temurin Java 8 / 17 / 21"]
    Agent -->|Sandboxed I/O| FS[("Linux Filesystem<br/>Worlds / Mods / Backups")]
```

* **Control Plane (`panel_mc/`, `dashboard/`):** Multi-server web dashboard, user management, configuration generator (`server.properties`), scheduled tasks, mod presets, and REST proxy endpoints.
* **Node Agent (`agent/mc_agent.py`, `agent/agent_extras.py`):** Lightweight local daemon authenticated via `MC_AGENT_TOKEN` that handles OS process lifecycles, telemetry, file operations, backups, and Modrinth downloads.

---

## Key Features

* **Server Lifecycle & Multi-Java Runtime:** Start, stop, restart, live log streaming, console command execution, automated server binary installation, and automatic Java version selection (Temurin 8, 17, or 21) based on server version.
* **Real-Time Telemetry:** CPU utilization, RAM allocation/usage, TPS tracking, and uptime reporting using `psutil`.
* **Safe File, World & Backup Manager:** Path-traversal-protected file browser/editor (`_safe_path`), world metadata inspection, and manual/automated backups.
* **Modrinth Integration & Modpack Export:** Search and install addons directly from the Modrinth API, upload custom `.jar` files, switch staged mod presets (`ModPreset`), and generate downloadable client `modpack.zip` archives.
* **Automation & Game Master Controls:** Scheduled jobs (restarts, backups, announcements, commands, world border expansion), auto-shutdown on inactivity, and dynamic datapack generation for progression item-blocking.
* **Production Linux Setup:** Ready-to-use `systemd` service units (`deploy/gtehost-web.service`, `deploy/gtehost-agent.service`) and WhiteNoise static asset serving.

---
## Screenshots

### Control Panel & Real-Time Telemetry
![Control Panel](screenshots/Dashboard.png)

### Live Console & Server Management
![Live Console](screenshots/Console.png)

### Addon Manager & Modrinth Integration
![Addon Manager](screenshots/Addons.png)

---
## Tech Stack

| Layer | Technologies |
| :--- | :--- |
| **Web Control Plane** | Python 3, Django 5, Gunicorn, WhiteNoise, Tailwind CSS, Vanilla JS |
| **Node Agent** | Flask, `psutil`, `requests`, `python-dotenv` |
| **Infrastructure** | Debian 13 (headless), `systemd`, Adoptium Temurin JDK (8/17/21), Tailscale |

---

## Quick Start

### 1. Clone and configure environment
```bash
git clone [https://github.com/iafrank/gtehost-panel.git](https://github.com/iafrank/gtehost-panel.git)
cd gtehost-panel
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```
Edit `.env` to set `DJANGO_SECRET_KEY`, `MC_AGENT_TOKEN`, `MC_BASE_DIR`, and your Java binary paths.

### 2. Initialize database and static files
```bash
python manage.py migrate
python manage.py createsuperuser
python manage.py collectstatic --noinput
```

### 3. Run services (development)
```bash
# Terminal 1 — Node Agent
python agent/mc_agent.py

# Terminal 2 — Web Control Panel
gunicorn --workers 3 --bind 127.0.0.1:8000 panel_mc.wsgi:application
```

For headless Linux deployment with `systemd` and HTTPS via Tailscale, see `deploy/README_MINIPC.md`.

---

## Security Highlights

* All credentials, allowed hosts, and API tokens are loaded from environment variables (`.env` excluded via `.gitignore`).
* Agent endpoints require token authentication (`require_token`) and are bound to localhost (`127.0.0.1`) by default.
* File management enforces strict root-boundary resolution (`_safe_path`) to prevent directory traversal.

---

## License

Released under the [MIT License](LICENSE).
