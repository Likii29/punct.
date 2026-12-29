# Connecting outside services

All values go in `apps/api/.env`. Restart after changing them. Nothing here has been run against the live services yet: the code follows their documented protocols and is tested against stand-ins.

## OpenAI
Create a key at platform.openai.com and set `OPENAI_API_KEY`. `OPENAI_MODEL` and `OPENAI_TRANSCRIBE_MODEL` choose the models. Set a monthly limit there: every conversation with new messages is read once, a few seconds after people stop typing.

## Google (Gmail and Calendar)
1. In Google Cloud, create a project and enable the Gmail API and the Google Calendar API.
2. Set up the OAuth consent screen with these scopes: `gmail.readonly`, `gmail.send`, `calendar.events`, `calendar.freebusy`.
3. Create an OAuth client of type Web application, with the redirect address `WEB_URL/integrations/callback` (locally `http://localhost:3000/integrations/callback`).
4. Set `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`.

While the app is in testing, only test users you list can connect. Reading Gmail needs Google's verification and a security assessment before the public can use it.

## Zoom
1. In the Zoom App Marketplace, create an OAuth app that an account administrator installs, with redirect address `WEB_URL/integrations/callback` and permission to read cloud recordings and the user's profile.
2. Subscribe to the event **Recording Transcript files have completed**, sent to `API_URL/v1/webhooks/zoom`. The API must be reachable from the internet.
3. Set `ZOOM_CLIENT_ID`, `ZOOM_CLIENT_SECRET` and `ZOOM_WEBHOOK_SECRET` (the app's Secret Token).

Zoom only makes transcripts for cloud recordings with audio transcription turned on.

## WhatsApp Business
1. In Meta for Developers, create an app with WhatsApp, and add a business phone number.
2. Set `WHATSAPP_APP_SECRET` (the app's secret) and choose any random `WHATSAPP_VERIFY_TOKEN`.
3. Set the webhook to `API_URL/v1/webhooks/whatsapp` with that verify token, and subscribe to `messages`.
4. In Punct., an administrator enters the phone number ID and a permanent system user token.

Free-form replies are allowed for 24 hours after a customer writes. After that, Meta requires an approved template.

## LiveKit
Locally, `brew install livekit`; `dev/start.sh` starts it. In production, create a LiveKit Cloud project and set the three `LIVEKIT_*` values. Recording also needs the `RECORDING_S3_*` values for a bucket.
