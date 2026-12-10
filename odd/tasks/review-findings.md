Objective: fix every finding of the 2026-11-22 full review (security, bugs, unnecessary code).
Branch: fix/review-findings. Delivery: ask-on-risk. Runners: backend `.venv/Scripts/python.exe -m pytest`, frontend `npx vitest run`.

## Specs

- S1 SSRF: scraper browser requests must not reach non-public hosts through redirects or DNS rebinding; dry-run must not echo internal content.
- S2 Applicator: every browser request of the auto-applicator goes through the same public-URL guard; job title/company are fenced as untrusted data in the cover-letter prompt.
- S3 Migration chain 001-007 is committed and linear (done in 3381bf0).
- S4 DB backups (`*.db.bak*`) and LinkedIn auth state are ignored by git and docker.
- S5 Debug/insecure defaults are not enabled implicitly in docker-compose.
- S6 Scheduler includes users who only enabled built-in portals via preferences; built-in toggle is safe under concurrent requests.
- S7 Frontend: logout clears the query cache; expired session redirects to login; CV upload/download use token refresh; profile save errors are shown; 422 details render readable text; dry-run race fixed; timers cleaned; catch-all route.
- S8 CI typecheck actually checks files; CI permissions are read-only; `make test` does not hide frontend failures.
- S9 Infra: nginx unprivileged, tighter CSP, index.html no-cache; compose healthcheck does not leak the Redis password; start.ps1 Redis check works.
- S10 Remove unnecessary code: stale builtin scraper modules, celery_beat_start.py, tsbuildinfo, root .dockerignore, unused frontend helpers/deps, duplicated focusRing, dead nginx block.
- S11 Security edge gaps: LinkedIn login only for real linkedin.com hosts; internal error text not exposed to users; token revocation same-second gap.

## Tasks

- T1 S3 inline — done 3381bf0
- T2 S1,S2,S11 inline — done 83cbf8f
- T3 S5,S6 inline — done 3e14ffa (S6), d922db1 (S5)
- T4 S7,S10(frontend) delegated — done 41bce2f
- T5 S4,S8,S9,S10(infra) inline — done d922db1
- T6 S10(backend) inline — done 682f225, 09d3f9d

## Log

- L1 (2026-11-22) User: "revisa esto C:\Users\Familia Becerra\Documents\Practicas\search_jobs que todo este prolijo, sin errores, sin fallos de seguirdad, bugs o codigo innecesario"
- L2 (2026-11-22) User chose "Todo el reporte" (fix every reported finding).
- L3 (2026-11-22) User: "Cuando termines apaga el ordenador vale"
- L4 Evidence: backend 474 passed (pytest), ruff clean; frontend tsc -b 0 errors (45 files), eslint 0, vitest 25 passed. Docker images and nginx config not built or run.
- L5 Not changed on purpose: same-second token revocation (existing test pins fresh login right after reset), FORWARDED_ALLOW_IPS (host traffic arrives through the docker gateway), disabled user portal vs built-in dedup (product decision), is_builtin/user_id CHECK constraint (needs a migration), action SHA pinning (needs verified SHAs). DNS rebinding remains a documented residual risk.
- L6 Next: commit frontend once GGA auth works (`git add frontend/src frontend/vitest.config.ts && git commit`); vite.config.ts and README dev-proxy change still uncommitted. Engram mirror pending.
