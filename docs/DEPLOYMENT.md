# Deployment

Not yet done or tested against live services. These are the steps the code is built for.

## 1. Supabase

1. Create a project.
2. Apply the files in `supabase/migrations`, in order: `supabase init`, `supabase link`, `supabase db push`, or paste them into the SQL editor. **Never run `dev/bootstrap.sql` or `dev/seed.py` there.**
3. Authentication > URL configuration: set the site URL and add `https://YOUR-APP/auth/callback**` as a redirect URL.
4. Keep email confirmation on, set the minimum password length to 8 and configure a mail sender.
5. Create a **private** Storage bucket called `punct`.
6. For Google sign-in, enable the provider and set `NEXT_PUBLIC_GOOGLE_AUTH=true` in the web app.

## 2. API

`apps/api/Dockerfile` runs on any container host. Set the variables in `apps/api/.env.example`, with:

- `ENVIRONMENT=production` (requires https URLs and Redis)
- `DATABASE_URL` from Supabase > Connect. Use the direct or **session** connection; live updates don't work through the transaction pooler
- `API_URL` and `WEB_URL`, both https
- `APP_SECRET` from `openssl rand -hex 32`. Keep it safe: changing it disconnects every integration
- `STORAGE_BACKEND=supabase` and `SUPABASE_SERVICE_KEY`. This key bypasses all permissions, so it belongs only here
- `REDIS_URL`, so rate limits are shared between instances
- `TRUST_PROXY=true` only if your host overwrites `X-Forwarded-For`
- `SMTP_*` and `EMAIL_FROM` for invitation emails

Health check: `/ready`. The host must allow WebSockets.

Run the **worker** as a second service from the same image and variables, with the command `python -m app.worker`. Without it there are no reminders, AI, briefings or email syncing.

For AI, video and integrations, see INTEGRATIONS.md.

## 3. Web app

Import the repository in Vercel with `apps/web` as the root directory, and set the variables in `apps/web/.env.example`. They are built into the app, so redeploy after changing them.

## 4. Check

Sign up, create a workspace, invite a second address, accept from another browser, then suspend that person and confirm they lose access.
