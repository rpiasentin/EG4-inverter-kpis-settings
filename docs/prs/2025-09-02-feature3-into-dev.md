Title: Step 3 — Categories as editing hub (staging + apply + verify)

Base: dev
Head: feature/3-staged-edits-workflow-new

Summary
- Make Categories the single place to find, stage, and apply setting changes.
- Remove legacy "6) Staged edits" flow; reduce menu hops.
- Add clear progress (spinner + elapsed) for Apply.

Details
- Categories (fresh): auto-opens from Settings.
- In Categories:
  - e: edit by item number (stage old→new)
  - a: Apply staged; writes settings, re-reads full snapshot, verifies each key; prints OK/FAIL and keeps failures staged
  - s: Save staged to data/staged_edits.json (serial, baseline_ts, created_ts, list)
  - p: Preview staged (paged)
  - c: Clear staged
  - r: Refresh baseline (API read + DB save)
  - /=filter; d: diagnostics; b/ESC: back; m: main; q: quit
  - One-line staged summary always visible above legend
- Legends and UI updated; lists are paged (Space to continue).

Why
- Users think by "category" first; staging + apply belongs where they browse.
- Immediate feedback during Apply builds trust; verification is explicit.

Verification
1) make cli → Settings (fresh) auto-opens Categories
2) Pick category → e → item number → new value → a (Apply)
3) Watch spinner + elapsed; then per-setting results
4) Failures remain staged; p to review, s to save JSON, or fix and re-apply

Notes
- External-change guard is next (Step 4). This PR does not block writes if baseline drifted; it verifies post-write and reports FAILs.
