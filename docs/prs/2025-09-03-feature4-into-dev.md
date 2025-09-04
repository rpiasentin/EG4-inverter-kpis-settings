Title: Step 4 — Categories apply with progress, retries; drift guard disabled

Base: dev
Head: feature/4-preflight-apply-verify

Summary
- Improve user confidence and reliability during apply:
  - Live progress (spinner + elapsed) through write + verify stages
  - Per-key write progress lines ("Writing i/N: KEY -> VALUE")
  - Verify retries (up to 3 attempts with short backoff) to reduce false FAILs after write
  - Drift guard disabled by default (for testing responsiveness); can be reintroduced as a toggle later

User Flow (Categories)
- Stage via `e` (edit by item number)
- `a` Apply: performs writes, then re-reads and verifies each staged key
  - Shows spinner + elapsed throughout; prints per-setting OK/FAIL
  - Failures remain staged for review/retry
- `r` Refresh baseline; `/` filter; `s` save JSON; `p` preview; `c` clear; `d` diagnostics; `b`/Esc back; `m` main; `q` quit

Why
- Earlier apply felt "blank" under intermittent API/verify failures; progress and retries keep users informed and reduce false negatives.

Notes
- External-change (drift) guard is disabled here to prioritize responsiveness; can be re-enabled later behind a flag.

Verification
1) `make cli` → Settings (fresh) → Categories
2) Stage a key (e) → `a` Apply
3) Observe per-key write lines, spinner + elapsed; verify result lines
4) On FAIL, press `r` to refresh baseline and retry or adjust value
