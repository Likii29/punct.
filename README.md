# Punct.

Every conversation. Every commitment. Accounted for.

Team messaging, video meetings and a Promise Ledger that keeps track of who said they'd do what, by when.

## Run it

Requirements: Node 20.9+, [uv](https://docs.astral.sh/uv/), `psql`, and either Docker or a local Postgres 15+.
On a Mac: `brew install node uv libpq livekit && brew link --force libpq`, plus Docker Desktop.

```bash
dev/setup.sh    # dependencies, env files, database, demo company
dev/start.sh    # http://localhost:3000
```

Sign in as `asha@northbeam.example` with password `punct-demo` (owner). `dev@` (administrator), `mira@` (manager) and `jonas@` (employee) use the same password. Open a second browser profile as Mira to see messages arrive live.

If you ran an earlier version, copy the new settings from `apps/api/.env.example` into your `.env`, then run `dev/db.sh`, which **wipes the local database**, and `cd apps/api && uv run python ../../dev/seed.py`.

If you use your own Postgres instead of Docker, create the login first:
`createuser -s punct && psql postgres -c "alter role punct password 'punct'"`.

## What works straight away, and what needs a key

| | |
| --- | --- |
| Messaging, ledger, reminders, escalation, calendar, appointments, analytics, search | Works straight away |
| Video | Works locally with `livekit-server` installed |
| Commitment detection, summaries, transcription, assistant | Add `OPENAI_API_KEY` to `apps/api/.env` and restart |
| Emails | Add the `SMTP_*` settings. Until then the app gives you links to share |
| Gmail, Google Calendar, Zoom, WhatsApp | See [docs/INTEGRATIONS.md](docs/INTEGRATIONS.md) |

## Chrome extension

`dev/setup.sh` builds it. In Chrome open `chrome://extensions`, turn on Developer mode, press Load unpacked and choose `apps/extension/dist`. Then press Connect in the extension.

For a deployed site: `cd apps/extension && PUNCT_WEB_URL=https://… PUNCT_API_URL=https://… npm run build`.

## Test it

```bash
cd apps/api && uv run pytest     # rules, privacy, AI handling and integrations, on real Postgres
cd apps/web && npx playwright install chromium && npm run test:e2e   # needs dev/start.sh running and the demo company
```

## What's here

| Path | What it is |
| --- | --- |
| `apps/web` | Next.js app. Colours and fonts are all in `app/globals.css` |
| `apps/api` | FastAPI service (`app.main`) and background worker (`app.worker`). API reference at http://localhost:8000/docs |
| `apps/extension` | Chrome extension |
| `supabase/migrations` | Database schema, permissions and Row Level Security |
| `dev` | Local-only tools, including a stand-in for Supabase Auth |
| `docs` | [Architecture](docs/ARCHITECTURE.md), [integrations](docs/INTEGRATIONS.md), [deployment](docs/DEPLOYMENT.md), [status](docs/ROADMAP.md) |

After changing an API endpoint, run `dev/api-types.sh` to regenerate the web app's types.
