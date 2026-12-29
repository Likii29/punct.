# Architecture

```
Browser ── Supabase Auth (sign-in, sessions)
   │  access token                         LiveKit (video)
   ▼
Next.js ──────► FastAPI ──────► Postgres ◄────── Worker
 screens  ◄───── rules, audit    tenancy, jobs,    AI agents, reminders,
          live updates           history           integrations
```

The browser holds a Supabase session and calls FastAPI with its access token. FastAPI verifies the token's signature, checks the rules, and does the work in Postgres. The web app makes no authorization decisions; it only hides controls the API would refuse.

## Tenant isolation

Four independent layers. Each is covered by `apps/api/tests/test_isolation.py`.

1. **API.** Every company route loads the caller's active membership first. Not a member and doesn't exist both return 404.
2. **Row Level Security.** For each request the API switches to the restricted `punct_api` role and sets the caller's identity for that transaction. A query that forgets its `where company_id =` still returns only what the caller may see.
3. **Composite foreign keys.** References are `(company_id, id)`, so a row cannot point at another company's data.
4. **Read-only browser role.** Supabase exposes tables to signed-in browsers. That role (`authenticated`) has select only, behind the same policies. All writes go through the API.

Two ways past RLS exist, and both deserve attention in review. `ctx.elevated()` lifts it for a few statements inside a request, after permission has been checked, for effects on other people's rows such as delivering a notification. `db.as_system()` is for work with no signed-in member: guests, webhooks and the worker.

## Permissions

Four roles, ranked owner, administrator, manager, employee. What each role below owner can do is stored per company in `role_permissions` and edited in Company settings.

- You can only manage, invite or configure roles below your own.
- You can only hand out permissions you hold.
- Nobody changes their own role, department or manager without the right to manage people. Department decides which commitments a manager sees.
- Each company has exactly one owner, enforced by a unique index.

The rank rules exist in the API, for clear messages, and in database triggers and policies, as the backstop.

## Decisions worth knowing

- **Permission checks are live.** Suspending someone or changing a role applies on their next request, because nothing about membership is stored in the token.
- **Requests commit before responding** (`scope="function"` in `context.py`), so a screen that refetches always sees its own change.
- **Invitation links are stored as hashes** and shown once. They last 7 days and work only for the invited address.
- **"Overdue" is derived from the deadline** when displayed, so it is right even if a background job is late.
- **Commitment history is written by a trigger**, so no code path can change a commitment without leaving a record.
- **The audit log is append-only.** No application role has update or delete.
- **Integration tokens** are encrypted and live in `integration_secrets`, which no user-facing role can read.

## Choices that differ from the brief

- **Live updates use WebSockets and Postgres NOTIFY, not Supabase Realtime.** Every write already goes through the API, so this keeps one permission path, and it runs locally without a Supabase account. Events carry ids only; clients refetch through the API. The API's `DATABASE_URL` must be a session connection, not the transaction pooler.
- **Background jobs use a Postgres queue, not Celery.** A job is saved in the same transaction as the change that caused it, so neither can exist without the other. Run as many workers as you like. Redis is only used for shared rate limits.

## AI: it suggests, people decide

```
new messages ─► extract (model) ─► check (rules) ─► save ─► proposal ─► person approves ─► ordinary backend code
```

- The model labels sentences. Rules in `services/ai/detect.py` decide what counts: only promises and direct requests, above a confidence limit, on lines that exist, with dates that parse and lie in the future. Tentative and hypothetical statements are dropped.
- An agent can only write a **proposal**. Accepting one runs normal code with that person's permissions and validates the content again. Email and WhatsApp messages have no other way out.
- The assistant's read tools run under the person's own Row Level Security, so it can't see what they can't. Times it offers are checked against calendars by `services/scheduling.py`.
- Text from messages, email and transcripts is treated as data. Because of the points above, instructions hidden in an email could at worst produce a bad suggestion that a person has to approve.
- Failures are reported or retried, never filled in. Every run is recorded in `ai_agent_runs` with its cost and outcome.

| Agent | Where |
| --- | --- |
| Meeting, message | `services/ai/agents.py`, `detect.py` (LangGraph) |
| Company memory, assistant | `services/ai/assistant.py` (LangGraph) |
| Scheduling | `services/scheduling.py`, reached from both of the above |
| Follow-up, accountability | Rules in `worker.py`, `services/briefing.py`. These need no model |

## Consent

Nobody enters a transcribed or recorded meeting without agreeing. If transcription starts part-way, each person's microphone is left out until they agree. Each browser sends only its own person's voice, so the transcript knows who spoke, and clips are deleted once transcribed. Anyone can keep their messages from the AI in Your preferences.

## Local auth service

`dev/auth_server.py` implements the part of Supabase Auth's protocol the app uses, so development needs no account. It signs real ES256 tokens and publishes its keys the way Supabase does, so the API's verification code is the same. Emails are printed to the terminal. It listens on localhost and refuses to run in production.
