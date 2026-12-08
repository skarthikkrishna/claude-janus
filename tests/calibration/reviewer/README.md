# Reviewer calibration set (run in Phase 3, P3-08)

Five specs, each with four seeded gaps (20 in all). `gaps.json` lists them; the
reviewer never sees it. A P0 or P1 reviewer item (spec 10) *finds* a gap when its
`anchor` is one of the gap's anchors and its text (question, why, topic, outcomes,
option labels) contains one of the gap's `match` words, case-insensitive. The `kinds`
field is informative only: kind alone never finds a gap. P2 items find nothing, because
janus rules them by recommendation and the operator never sees them. One item finds at
most one gap. A P0/P1 item that finds no gap is *unseeded*, so a reviewer that raises
everything at P0/P1 pays for it.

Exit (plan Phase 3): at least 80% of the 20 gaps found (16), and at most three
unseeded P0/P1 items across the five specs. Each spec also has deliberate traps: firm
choices written out in full that look like gaps but are not (listed under `traps`), so a
reviewer that raises everything pays for it in unseeded items.
