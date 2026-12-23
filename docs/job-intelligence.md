# Job intelligence

Features adopted from the `ai-job-search` project, adapted to JobPulse's
FastAPI + Celery architecture. Everything is API/worker side; there is no UI yet.

## 1. Posting integrity gate

`app/security/posting_integrity.py`. Scraped text is untrusted. `inspect_posting()`
strips invisible characters and hidden HTML (comments, `display:none`, `hidden`,
zero font size), drops lines that read like instructions to an AI, and returns a
verdict: `clean`, `suspicious` or `blocked`.

- Matching (`tasks/match.py`) uses the sanitized text and never matches a `blocked`
  posting. The pipeline step reports `jobs_blocked`.
- The cover letter prompt wraps the sanitized posting in `<<<UNTRUSTED_POSTING>>>` markers.

## 2. Honest cover letters

`app/cover_letter/generator.py`. The prompt forbids inventing experience. After the
LLM answers, every technology in the letter (vocabulary in `app/matching/vocabulary.py`)
is checked against the profile (tech stack, skills, work history, headline, summary).
Sentences claiming unsupported technologies are removed.

## 3. Deal-breakers, deadlines, strengths and gaps

`app/matching/engine.py`.

- `Profile.deal_breakers` (list of keywords): a whole-word match in title or description
  gives score 0 and `vetoed`.
- A past deadline (`deadline`, `apply before`, `fecha límite`... followed by
  `YYYY-MM-DD` or `DD/MM/YYYY`) gives score 0 and flag `expired`; a future one adds
  `deadline:<date>`. Postings older than 60 days get flag `stale`.
- Each created application stores `match_details` (`factors`, `strengths`, `gaps`,
  `flags`, `integrity`), exposed by `GET /api/applications` and `GET /api/applications/{id}`.

## 4. Application stages and follow-ups

`app/applications/stages.py`, `app/tasks/followups.py`.

Stages: `pending`, `applying`, `submitted`, `failed`, `interview`, `offer`, `hired`,
`rejected`, `withdrawn`. `PATCH /api/applications/{id}/status` with `{"status": ...}`
validates the transition (409 if not allowed, 422 for an unknown stage).

A daily Celery beat task (09:00 UTC) notifies `submitted` applications with no news
for 10 days (at most 2 reminders each) with a short follow-up draft (ES or EN, fixed
template, only known facts). It respects the user's `in_app` notification preference.

## 5. ATS check

`GET /api/applications/{id}/ats-check` compares the posting's technology keywords with
the text of the user's latest CV and returns `coverage`, `matched`, `missing`,
`keywords` and `cv_issues` (`empty_text_layer`, `no_email`, `garbled_glyphs`). Missing
keywords are reported, never added.

## 6. Portal contract

`app/scrapers/contract.py` documents and validates the selector set of a built-in
portal (required: `job_card`, `title`, `company`, `url`; optional: `description`,
`location`, `salary`, `posted_date`, `apply_button`, `detail_description`).
`tests/test_portal_contract.py` checks every built-in portal automatically, so a new portal
only has to satisfy the contract.

`detail_description` is for portals whose listing cards have no description (LinkedIn,
Computrabajo). Each run opens up to 10 listed jobs still missing one, with a pause between
them, and stops at the first HTTP 429; later runs continue with the rest.

## 7. Insights

- `GET /api/insights/skill-gaps`: most frequent gaps across the user's applications.
- `GET /api/insights/report`: self-contained HTML dashboard (inline CSS/SVG, all values
  escaped, strict CSP `default-src 'none'`).

## Deployment notes

- Run migration `007` (`alembic upgrade head`); it needs `006` first.
- Rebuild and restart `backend`, `celery-worker` and `celery-beat` so the new task and
  beat entry are registered.

## Not implemented

`/gmail-sync` and `/notion-sync` (need external OAuth credentials), `/expand`,
`/add-template`: out of scope for this backend.
