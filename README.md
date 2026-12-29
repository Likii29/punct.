# Punct. | AI-Powered Team Communication and Accountability Platform

**Every conversation. Every commitment. Accounted for.**

Teams agree to things all day in chats and meetings, then forget half of them. Punct. brings messaging, video meetings and a **Promise Ledger** together in one place, so it's always clear who said they'd do what, and by when.

![The Punct. dashboard, showing overdue work, suggestions and upcoming meetings](docs/screenshots/punct-dashboard.png)

## How it works

1. Someone writes "I'll send the client the updated quotation tomorrow."
2. AI spots the promise and suggests a commitment, with the person and the deadline filled in.
3. That person confirms it, corrects it or dismisses it.
4. Punct. sends reminders, flags it when it's overdue, and escalates it if nothing happens.

The AI only suggests. A person decides what gets saved, and approves every email or message before it leaves the company. You can also add commitments by hand, with no AI at all.

![A promise in a chat, turned into a suggested commitment](docs/screenshots/punct-messages.png)

## Features

- **Promise Ledger:** confirm, reschedule, dispute or complete commitments, with evidence, reminders and a full history
- **Live messaging:** direct chats, groups and channels, with files, voice messages, reactions, typing and read receipts
- **Meetings:** video rooms, screen sharing, chat, shared notes and guest links
- **AI assistant:** answers questions using only what you're allowed to see, and prepares actions for your approval
- **Meeting intelligence:** transcripts, summaries, decisions and action items, only after people agree to be transcribed
- **Calendar:** appointments, times when everyone is free, and links for guests to accept
- **Analytics:** completion rates, late work and repeated delays
- **Company workspaces:** invitations, departments, four roles, configurable permissions and an audit log
- **Integrations:** Gmail, Google Calendar, Zoom and WhatsApp Business
- **Chrome extension:** capture a commitment from any web page

![The Promise Ledger, listing commitments by status](docs/screenshots/punct-ledger.png)

## Built with

| Part | Technology |
| --- | --- |
| Web app | Next.js, React, TypeScript, Tailwind CSS |
| API and background worker | Python, FastAPI, WebSockets |
| Database | PostgreSQL with Row Level Security, designed for Supabase |
| Sign-in | Supabase Auth, with a local stand-in for development |
| Video | LiveKit |
| AI | OpenAI API, LangGraph |
| Extension | Chrome Manifest V3, React |

```mermaid
flowchart LR
  Browser[Web app] --> API[FastAPI]
  Extension[Chrome extension] --> API
  Browser <--> LiveKit[LiveKit video]
  API <--> DB[(PostgreSQL)]
  DB <--> Worker[Background worker]
  Worker --> AI[OpenAI]
  API --> AI
  Worker <--> Apps[Gmail, Calendar, Zoom]
```

Companies are kept apart in the database itself, not only in the app. [Architecture](docs/ARCHITECTURE.md) explains how, and why.

## Getting started on a Mac

You need [Homebrew](https://brew.sh). Docker isn't required.

**1. Install the tools**

```bash
brew install node uv livekit postgresql@17
brew services start postgresql@17
export PATH="$(brew --prefix)/opt/postgresql@17/bin:$PATH"
```

If another version of Postgres is already running, stop it first, for example with `brew services stop postgresql@14`. Punct. needs version 15 or newer.

**2. Create the database login**

```bash
psql -h localhost postgres -c "create role punct login superuser password 'punct'"
```

This login is for local development only.

**3. Set up and start**

```bash
git clone https://github.com/Likii29/punct.git
cd punct
dev/setup.sh
dev/start.sh
```

**4. Open http://localhost:3000** and sign in with a demo account. The password for all of them is `punct-demo`.

| Email | Role |
| --- | --- |
| `asha@northbeam.example` | Owner |
| `dev@northbeam.example` | Administrator |
| `mira@northbeam.example` | Manager |
| `jonas@northbeam.example` | Employee |

To see messages arrive live, sign in as Mira in a private window.

> Run `dev/setup.sh` only once. Running it again erases the local database and restores the demo data. After that, use `dev/start.sh` to start and `Ctrl+C` to stop.

On other systems, install Node 20.9+, uv, `psql` and Postgres 15+. If Docker is installed, `dev/setup.sh` can run Postgres for you.

## Optional services

Messaging, the ledger, reminders, calendar, search and analytics need no keys. For the rest, add settings to `apps/api/.env` and restart. Never commit that file.

| Feature | What it needs |
| --- | --- |
| Commitment detection, summaries, transcription, assistant | `OPENAI_API_KEY`, with API credit |
| Video | `livekit-server` locally, or LiveKit Cloud |
| Email | `SMTP_*` settings. Until then, the app gives you links to share |
| Gmail, Calendar, Zoom, WhatsApp | [Integration setup](docs/INTEGRATIONS.md) |

**Chrome extension:** open `chrome://extensions`, turn on Developer mode, choose **Load unpacked** and select `apps/extension/dist`. Then press **Connect** in the extension.

## Tests

```bash
cd apps/api && uv run pytest
cd apps/web && npx playwright install chromium && npm run test:e2e
```

The browser tests need the app running with the demo company.

## Project status

Punct. runs locally and is in active development. It hasn't been deployed. AI and the outside integrations have been tested against simulated services, so expect some work when connecting live accounts. [Status and known limits](docs/ROADMAP.md) has the details.

## Project structure

```
apps/web              Next.js web app
apps/api              FastAPI service and background worker
apps/extension        Chrome extension
supabase/migrations   Database schema and security policies
dev                   Local development tools
docs                  Architecture, integrations, deployment, status
```

After changing an API endpoint, run `dev/api-types.sh` to update the web app's types.

## Author

Built by [Likith](https://github.com/Likii29).
