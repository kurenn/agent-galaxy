### 2026-12-26 — Compacted messages are not ordered by event time

**Context:** Compaction carries earlier messages forward with new row ids; this change tests copied stretches.
**Tags:** compaction, messages, timestamp, id, flights
**Affected paths:** dashboard/galaxy_graph.py
**Learning:** Message id order in a compacted session is not time order, and a row is not necessarily a distinct event.
**How to apply:** Identify copies before sequencing events or counting rows; do not infer timestamps from ids.
