Title: Merge dev into main — CLI UX, Settings views, DB helpers, docs

Summary
- Merge dev into main to bring recent CLI UX improvements, Settings Essentials/Categories views, DB lifecycle helpers, and updated documentation.

Highlights
- CLI UX
  - Diagnostics hotkey (`d`) showing sync progress, last ok age, next ETA, and last error.
  - Single-key navigation (digits select; `b`/Esc back) and paged output (Space to continue).
  - Legends on screens to guide available keys.
- Settings
  - Essentials (view): Float, Charge/Absorption, PV Start voltages.
  - Categories (view): Two-pane, read-only categories with filter (`/`) and paging.
  - Full settings (view/edit): Numbered list, verify-on-write via re-read.
- Backend/DB
  - Makefile helpers: `db-init`, `db-clean`, `db-reinit`, `db-status`, `pre-merge-db-clean`.
  - Local SQLite file untracked in Git to avoid merge conflicts (`data/eg4.db`).
- Documentation
  - README updated with current CLI behavior, shortcuts, DB helpers, and roadmap.

Breaking/Notable Changes
- `data/eg4.db` is no longer tracked by Git. Use Makefile DB helpers to manage the schema locally.

Verification
1) `make venv && make deps`
2) `make db-reinit` (optional fresh DB)
3) `make cli` → verify:
   - Diagnostics hotkey works (shows sync line)
   - Settings gate turns green when fresh
   - Essentials and Categories views render
   - Full settings list pages and edits verify by re-read

Next Steps
- Feature 3 (staged edits, prepare-only) on `feature/3-staged-edits-workflow-new`
- Feature 4 (preflight refresh, external-change guard, apply + verify)
