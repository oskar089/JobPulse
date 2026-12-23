# Job intelligence (ideas adopted from ai-job-search)
Branch feat/job-intelligence. Backend only (API + Celery); no frontend changes.

## Specs
- S1 Posting integrity gate: scraped text is untrusted. Strip invisible chars/hidden HTML, detect instruction-shaped lines, verdict clean|suspicious|blocked. Applied before matching and cover letters. Blocked postings are never matched.
- S2 Cover letter honesty: prompt forbids inventing experience; letter claims are verified against the profile; unsupported technologies are removed from the letter.
- S3 ATS check: GET /api/applications/{id}/ats-check compares the posting's keywords with the user's latest CV text; returns coverage, matched, missing (gaps stay visible, never stuffed).
- S4 Application tracking: explicit stages, PATCH /api/applications/{id}/status with valid transitions, daily Celery task that notifies stale submitted applications (10 days, max 2 follow-ups) with a draft message.
- S5 Portal contract: documented and enforced by a test over every built-in portal.
- S6 Match with veto: profile deal_breakers veto a job; stale postings and deadlines are flagged; strengths and gaps are stored per application (match_details).
- S7 Insights: GET /api/insights/skill-gaps and GET /api/insights/report (self-contained HTML dashboard).
- Not implemented: gmail-sync (needs Google OAuth credentials), notion-sync, expand, add-template.

## Tasks
- T1 S1 posting_integrity + wiring | inline | commit 1
- T2 S2 cover letter honesty | inline | commit 2
- T3 S6 migration 007 + matching veto/details | worker | commit 3 (verified on throwaway Postgres: upgrade 001..007, downgrade 006, upgrade again; depends on user migration 006, still uncommitted)
- T4 S4 stages + follow-ups | inline | commit 4
- T5 S3 ATS + S7 insights + S5 contract | inline | commit 5
- T6 docs/job-intelligence.md + full verify | inline | commit 6

## Log
L1: "Dale capo aplica todos los puntos y que todo quede prolijo y funcionando, tambien cuando termines me explicas como funciona"
