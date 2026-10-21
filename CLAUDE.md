# Chicago Vehicle Atlas

## Resume first
Read `docs/PLAN.md`, `docs/PROGRESS.md`, `docs/SOURCES.md` (if present), and `docs/API.md`. Inspect git status before edits. The user's goal is an independent Chicago stolen/towed vehicle map with historical coverage, combinable record types and heatmap.

## Workflow
- Follow the recorded milestone plan; update `docs/PROGRESS.md` for every completed coding step, verification result, and blocker. Include concrete restart commands and next task.
- User authorized commit and GitHub push after each completed milestone. Never force push or commit data/secrets. Use a non-default branch for new work.
- Requested coding model: Opus 5, high effort. Do not misrepresent the actual model or alias resolution; planning session initially identified as Fable 5, not requested GPT-6.
- Commit trailers must name the model that actually wrote the change, e.g. `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`; never attribute work to a model that did not do it (verify from transcripts when subagents or workflows wrote code). If another model wrote all of the change, name that model even though a different session commits it; if several models contributed, add one `Co-Authored-By` trailer per contributing model. Use each model's real name, including non-Claude models. Pull request bodies end with `🤖 Generated with [Claude Code](https://claude.com/claude-code)`.

## Data integrity and privacy
Only ordinary authorized public access; no access-control/CAPTCHA bypass. Use polite sequential collection, bounded retries, saved checkpoints, fail visibly on changed schemas. No bulk Nominatim geocoding. Map occurrence blocks, never pound/storage addresses. Source records are not equivalent to unique crimes; preserve provenance and explain coverage differences. No fabricated live data. Keep VINs, plates, raw responses, cookies, tokens and SQLite databases out of Git and public API. Tests use clearly synthetic fixtures.

## Stack
React/TypeScript/Vite UI; Express/node:sqlite API (Node >=22.13); Python >=3.9 ingestion; Leaflet/OpenStreetMap. Contract: `docs/API.md`. Server and Python collector share `shared/schema.sql`. Runtime data belongs in ignored `data/`.
