# Status

| Phase | Built | Checked how |
| --- | --- | --- |
| 1 Foundation | Accounts, workspaces, roles, policies, audit log | Backend and browser tests |
| 2 Communication | Messaging, files, voice messages, presence, meetings, guest links, video | Messaging in two browsers. Video room, sharing and recording **not yet run against a LiveKit server** |
| 3 Promise Ledger | Lifecycle, reminders, evidence, escalation, analytics | Backend and browser tests |
| 4 AI | Detection, transcription, summaries, assistant, memory search | Against a scripted stand-in for OpenAI's API. **Quality with a real model is unmeasured** |
| 5 Agents | Scheduling, follow-up, escalation, daily briefing | Backend tests |
| 6 Integrations | Gmail, Google Calendar, Zoom, WhatsApp, Chrome extension | Extension in a real browser. The rest against stand-ins, **not live accounts** |
| 7 Polish | Responsive, dark mode, error states, CI, docs | Production build. **Not deployed** |

## Before real customers use it
1. Run it against real Supabase, LiveKit and OpenAI accounts, following DEPLOYMENT.md.
2. Measure detection on a few hundred of your own real messages. Adjust the prompt and the confidence limit in `services/ai/detect.py`. Keep the default of asking before saving until you trust it.
3. Get an independent security review, and legal advice on recording consent and data protection where your customers are.
4. Add billing. It wasn't in the brief and doesn't exist.

## Known limits
- Search matches words, not meaning. The assistant rephrases questions into keywords.
- Zoom speakers are matched to teammates by display name.
- Recordings are saved to your bucket, but there is no player in the app yet. The path is in the audit log.
- Inline scripts are allowed by the content security policy, because Next.js needs them without per-request nonces.
