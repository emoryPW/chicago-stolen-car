# Progress and restart ledger

## 2026-09-20 — step 1: foundation (completed and pushed)
- Inspected empty project directory; initialized Git with implementation branch `build/initial-platform`.
- Verified Node 26.7.0, npm 11.19.0, Python 3.9.6, and authenticated GitHub access. No matching pre-existing repository.
- Wrote persistent plan, contributor/resume instructions, and sensitive-data ignores.
- Data-source research delegated; first research agent failed to resume before returning any results, relaunched with explicit Opus selection.
- Next: finish API contract, commit/push foundation, implement frontend and backend, fold verified source findings into collectors.
- Foundation committed as a0c4b46 and pushed to private https://github.com/emoryPW/chicago-stolen-car (branch build/initial-platform).
- Verified live CPD blank results, cookie-free page=2, old TOW dates, six official code meanings, and five-year Socrata theft count. Evidence and gaps in docs/SOURCES.md; raw responses ignored under data/research/.
- Built-in `model=opus` incorrectly resolved to claude-opus-4-6-thinking and hit upstream quota errors; stopped those coding agents before any application code was written.
- Exact CLI model checks succeeded for `gpt-6-astra` and `claude-opus-5`. Continuing with exact model CLI invocations and `--effort high`; GPT-6 planning review runs before coding.
- No application code or imported production database yet.

## 2026-09-20 — planning review (documentation complete)
- Read project instructions, plan, contract, source investigation and this ledger. Accepted verified source findings without additional collection.
- Refined docs/PLAN.md and docs/API.md; added docs/PLANNING-REVIEW.md with approved implementation sequence and acceptance gates. Required exact-case CPD theft suppression with provenance/raw-record view, explicit partial runs, transactional checkpoint replay, observation TTL expiry and block-only public serialization.
- Verification: checked document semantics against SOURCES.md; no application code written, no collection jobs started, no runtime tests run. Reviewed supplied Git-status snapshot and read .git/HEAD confirming build/initial-platform. Live git status/diff, commit and push could not be run because this review has no terminal tool; coordinator must perform them. No runtime acceptance gate is marked passed.
- Preserved the coordinator's concurrent foundation-ledger update after the first append was rejected for a changed file.
- Restart: `cd /Users/qaxlaptop567423/Documents/chicago_stolen_car && git status --short --branch`; then `git diff -- docs/PLAN.md docs/API.md docs/PROGRESS.md` and `cat docs/PLANNING-REVIEW.md` (new review file may be untracked).
- Next: coordinator reviews the live changes, then starts milestone 2 shared schema, run ledger and synthetic ingestion/privacy/replay tests using the reviewed contract. Use bounded historical ingestion first; do not launch a full CPD crawl. Commit/push after the completed milestone under the existing authorization.
