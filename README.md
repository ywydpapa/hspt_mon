# hspt_mon

Minimal FastAPI project.

## Project structure

```text
app/
  api/
    routes/
      auth.py
      health.py
      root.py
    router.py
  auth.py
  database.py
  main.py
  settings.py
static/
  login.css
templates/
  login.html
  login_success.html
tests/
  conftest.py
  test_main.py
main.py
requirements.txt
```

## Run locally

Set `SESSION_SECRET_KEY` in `.env` to a random secret before starting the app.
For local development, create one with:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Set `SESSION_HTTPS_ONLY=true` when serving the app over HTTPS in production.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Open `http://127.0.0.1:8000` for the login page, or
`http://127.0.0.1:8000/docs` for the API documentation.

### Dedicated Telemetry Collector Process

Raw switchboard telemetry (voltage, energy, vibration changes, temperature) is
collected and aggregated by a separate process rather than the main web app:

```powershell
python -m app.collector --port 8001
```

Devices/gateways send raw measurements to `http://127.0.0.1:8001/ingest` (or
`/ingest/batch`). The collector detects vibration changes, aggregates window
summaries into MariaDB, and the main web app serves the organized results via
`/telemetry` and `/api/telemetry`.

### Linux systemd Service Auto-Start

Template unit files for both the main web server and the telemetry collector
are in `deploy/systemd/`:

- `deploy/systemd/hspt_mon.service` (port `8000`)
- `deploy/systemd/hspt_mon-collector.service` (port `8001`)

On the Linux server (with `.venv` and `.env` prepared, Python 3.10+):

```bash
chmod +x deploy/systemd/install.sh
./deploy/systemd/install.sh
```

Check status and logs with:

```bash
sudo systemctl status hspt_mon hspt_mon-collector
sudo journalctl -u hspt_mon -u hspt_mon-collector -f
```

### Nginx Reverse Proxy (Port 80 -> 8000)

To expose the main web app on port `80` via Nginx (`deploy/nginx/hspt_mon.conf`):

```bash
sudo apt update && sudo apt install -y nginx
chmod +x deploy/nginx/install_nginx.sh
./deploy/nginx/install_nginx.sh
```

The root page redirects to `/login`. Login accepts a username or email from the
`users` table and verifies `hashed_password` with bcrypt, matching the
authentication logic in `G:\\Github\\hspt_smon`. Inactive accounts are denied.
A successful login opens `/login/success`; unauthenticated requests to that
page return to the login form.

Run the tests with:

```powershell
pytest
```
