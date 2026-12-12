# OPERIX

Business management app: employees, clients, sales, tasks, performance, invoices,
reports, feedback and notifications. Flask + SQLite, server-rendered (Jinja2 + Chart.js).

## Run locally

    python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
    pip install -r requirements.txt
    python app.py                                        # http://127.0.0.1:8000

## Production

    gunicorn -w 2 -b 0.0.0.0:8000 app:app

or with Docker (data persists in the `operix-data` volume):

    docker build -t operix .
    docker run -p 8000:8000 -v operix-data:/data -e SECRET_KEY=... -e COOKIE_SECURE=1 operix

## Configuration (environment variables)

| Variable | Default | Purpose |
|---|---|---|
| `SECRET_KEY` (or `SESSION_SECRET`) | generated once, stored in `data/.secret_key` | Session signing key |
| `DATABASE_PATH` | `data/operix.db` | SQLite file location |
| `HOST` / `PORT` | `127.0.0.1` / `8000` | Dev server bind (`python app.py`) |
| `COOKIE_SECURE` | off | Set to `1` behind HTTPS |

The database schema is created/migrated automatically on startup. `GET /healthz` is a health check.
`data/operix.db` is your data from Replit; delete it for a fresh start.
