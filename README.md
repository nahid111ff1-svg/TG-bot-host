# Nahid Hosting — Premium Multi-Bot Hosting Panel

Flask-based bot hosting dashboard. Users can create starter bot files, upload project files or ZIP archives, edit UTF-8 text files in the browser, install packages, run supported entry files and inspect live logs.

## Features

### User dashboard
- Create starter projects for Python, JavaScript and Bash.
- Upload multiple files or a ZIP project (up to 200MB upload; ZIP extraction limited to 500 files and 200MB uncompressed).
- ZIP directory structure is preserved; unsafe paths and symlinks are rejected.
- Edit and save UTF-8 text files in the browser (up to 1MB per file).
- Run `.py`, `.js`, `.mjs`, `.cjs` and `.sh` entry files from the project root.
- Stop, restart, clear process, install Python/Node packages and view live logs.

### Owner dashboard
- Create, update, renew and remove user accounts.
- Configure plans and owner credentials.

## Deploy

1. Upload this project to a Python hosting service that supports Flask, subprocesses, persistent storage and background processes. Set `OWNER_USERNAME`, a strong `OWNER_PASSWORD`, and a long random `SECRET_KEY` environment variable before exposing the service. Keep `data/` and `user_files/` on persistent storage. The hosting provider must allow Python virtual environments, pip installs, and (for Node bots) Node.js/npm.

Install dependencies with `pip install -r requirements.txt`; run locally with `python app.py`.

## Important production security notes

This project starts customer-uploaded programs as operating-system subprocesses. The current implementation does **not** provide container/VM isolation, CPU/RAM quotas, network restrictions, per-user process limits, or a production-grade multi-tenant sandbox. Do not expose it as a public multi-user hosting service until each customer's workload is isolated (for example, separate containers with strict resource and network policies), secrets are protected, CSRF protection and rate limits are added, and persistent storage/backup are configured.

Use a strong `SECRET_KEY`; do not keep the sample owner credentials in production. Your hosting provider may use ephemeral storage; mount persistent storage for `data/` and `user_files/` or data may be lost after restart/redeploy.


## NahidHost feature update
- Admin can enable/disable Random User Login, set an account cap, and choose 24 hours, 15 days, or 30 days.
- Login page includes a show-password toggle.
- Admin credential form includes a show/hide password toggle. Password changes continue to use the existing current-password verification and secure hash storage.
- User dashboard includes a restricted project terminal (`help`, `pwd`, `whoami`, `ls`, `cat`, `mkdir`, `touch`, `rm`). Arbitrary shell execution is intentionally not exposed through the web terminal.
- Random access is disabled by default. Use a strong `SECRET_KEY` environment variable in production.


## Multi-bot workspace update

- Dashboard: create a bot by name and language, then open its dedicated workspace.
- Each bot's files are stored under `user_files/<username>/bots/<bot_id>/`.
- Bot metadata is stored in `data/bots.json`; process logs and uptime are tracked per bot while the app process is running.
- The bot panel supports ZIP extraction, individual source-file uploads, entry-file selection, code editing, start/stop/restart, logs, package installation and a restricted file-management terminal. Python package installation creates a `.venv` inside that bot workspace; Node.js installs run from that bot workspace.
- Existing files found directly in a user's old project folder are moved into a `Legacy Project` workspace the first time they open the new dashboard. No files are intentionally deleted by this migration. Keep a backup before upgrading.

### Important security note

The per-bot folders and built-in terminal commands are application-level workspace separation, **not operating-system sandboxing**. Uploaded Python/Node/Shell programs execute as the same OS account as the Flask service and may be able to access other files or system resources. Do not offer public multi-tenant hosting of untrusted code on a shared VPS/Termux process without adding per-bot containers or another OS-level sandbox, resource limits, network controls, and a non-privileged runtime user. The restricted web terminal does not make arbitrary uploaded code safe.

### Upgrade / run

1. Stop the old server and make a backup of the project folder and `data/` first.
2. Extract this ZIP over a separate clean copy of the project (do not overwrite the only production copy).
3. Install dependencies with `pip install -r requirements.txt`.
4. Start with `python app.py` or the supplied deployment start command.
5. Open the dashboard, create a bot, upload a ZIP or source files, confirm the Entry file, then Start Bot.

`SERVER_PORT` (or `PORT`) controls the Flask port; the default is `5000`. If that port is already in use, stop the existing process or set a different port.


## Nahid Hosting release notes
- Brand refreshed to Nahid Hosting with a responsive green/blue visual system.
- Pricing: 24 hours free, 7 days ৳50, 15 days ৳99, 30 days ৳199, lifetime ৳599. Each plan opens Telegram @nahidpro19 with a prefilled plan-specific message.
- Bot workspace accepts ZIP projects only; entry file detection is automatic.
- On Start, Python `requirements.txt` is installed into that bot's `.venv`; Node `package.json` triggers `npm install`. Additional package installs remain available in the package installer panel.
- Important: uploaded code runs with the hosting service's OS permissions. This project is suitable for a trusted/private deployment only until per-bot OS/container isolation, resource quotas, CSRF protection and rate limiting are added. Never host untrusted public code on a shared process.
