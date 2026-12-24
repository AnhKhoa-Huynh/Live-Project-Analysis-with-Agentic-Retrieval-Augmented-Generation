# Free deployment

This setup uses Render for the app, Neon for persistent PostgreSQL, and Gemini for model calls. Use their free plans and do not enable billing or automatic upgrades. Provider terms and quotas can change; review the displayed plan before creating resources.

## Accounts and secrets

1. Create a free [Neon](https://neon.com) project. Copy its pooled PostgreSQL connection string with `sslmode=require`. Store it as `DATABASE_URL` in Render, never in GitHub or chat.
2. Create a key at [Google AI Studio](https://aistudio.google.com/apikey) on a project without billing. Store it as `MODEL_API_KEY` in Render. The configured model is `gemini-2.5-flash-lite`; check that it remains available on your account's free tier.
3. In [Render](https://dashboard.render.com), connect this repository and create a Blueprint from `render.yaml`. Keep the web service plan **Free**. No Render database is declared: free Render PostgreSQL has a limited lifetime and is not the persistence choice here.
4. Set `THREADLINE_PUBLIC_ORIGIN` to the service's actual `https://...onrender.com` origin and `THREADLINE_ALLOWED_HOSTS` to a JSON list containing just that hostname, for example `["threadline-example.onrender.com"]`. Do not guess the hostname if Render assigns a suffix.
5. Retrieve the generated `THREADLINE_AUTH_PASSWORD` from Render's environment settings. The username is `owner`. Use a password manager. Restart/redeploy after all values are set.

Until these settings are complete, production startup deliberately fails. It must not silently serve fixtures, lose notes on disk, or expose saved runs without authentication.

GitHub public reads work without a token but have a low shared-IP quota. If necessary, add a fine-grained read-only token as `GITHUB_TOKEN`. Keep the repository public for the free model setup; do not add private company data without reviewing the provider's data terms. Saved notes and questions are also sent to the model.

## Verify the deployment

- `/health` responds without authentication; it is a liveness check, not proof of model or source access.
- `/api/runs` rejects an unauthenticated request with 401.
- Sign in through the browser, then open `/ready` to check database connectivity.
- Run a question about recent changes. Open the citations and confirm they point to the configured real repository. Confirm that the trace shows model usage, MCP calls and source snapshots.
- Save a note, restart the Render service, and confirm the note and run remain available.
- Delete the note and clear run history after the check if they are no longer useful.

Record the actual service URL and results only after these checks pass. No public deployment is asserted by this document.

## Operating limits

Run one worker. The app admits one active briefing per process and reserves at most 12 briefings per hour in the database; failed attempts still count. A run may make up to six provider requests because each of three model stages can retry once. These limits bound usage, but cannot guarantee provider quota availability. There is no automatic paid provider fallback.

Render's free service sleeps after inactivity and has an ephemeral filesystem. Neon holds the persistent state; do not replace it with a local SQLite file. Database data is deleted logically as retention expires or the owner clears it. Provider backups and exports have separate retention.

Use provider dashboards for availability, database usage and logs. Rotate compromised secrets in the provider and update Render. Redeploy a previously verified Git commit to roll back application code. Keep schema changes additive until a proper migration strategy is introduced. The current schema is created idempotently at startup; there are no destructive migrations.

This is a portfolio-scale, single-owner deployment with cold starts and quotas, not a service with an uptime guarantee. HTTP Basic over HTTPS provides owner access; there is no logout/session management or multi-user permission model. Close the browser session after using a shared device.

References: [Render free service limits](https://render.com/docs/free), [Neon plans](https://neon.com/pricing), [Gemini pricing and data terms](https://aistudio.google.com/docs/pricing).
