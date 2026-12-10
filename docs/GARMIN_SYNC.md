# Garmin Connect → Neon sync

This branch adds an isolated, read-only Garmin Personal API importer. It does not modify Home AI Core's Alice webhook, family profiles, or memory tables.

## What it imports

- Activity summaries for the rolling last 90 days.
- Full activity detail for newly seen activities (including available laps/splits).
- Daily summary, sleep, HRV, Body Battery, stress, and the day's activity list for the last 7 days.
- Raw Garmin responses are preserved as JSONB so additional metrics can be extracted later without losing source fields.

Tables are created idempotently by the importer:
- `public.garmin_activities`
- `public.garmin_daily_metrics`

The Garmin Personal API is read-only. The importer never modifies Garmin Connect.

## Enable after review

1. Merge this branch into `main` only after reviewing the PR.
2. In GitHub → repository Settings → Secrets and variables → Actions → New repository secret, add:
   - `GARMIN_PERSONAL_API_KEY`: a key created in Garmin Connect → Settings → Personal API.
   - `DATABASE_URL`: the Neon connection string for the existing `home-ai` production database. Use the pooled connection string and keep it secret.
3. Open Actions → Garmin Connect sync → Run workflow for the first import.
4. Check the run summary. The workflow then runs daily at 02:23 UTC.

Do not put either secret in Git, an issue, a PR comment, or a chat message. Use a dedicated, least-privilege Neon role for these two tables if you want to tighten database permissions further.
