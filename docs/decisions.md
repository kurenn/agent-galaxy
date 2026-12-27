# Decisions

Dated, evidenced decision log: one entry per decision that future work needs to know about before
changing the same area. Not a changelog. An entry needs a rationale stated in its source, or two
independent signals. Keep entries short, because they are found by plain-text search.

## Entry format

```
## YYYY-MM-DD — <short decision title>

- **Decision:** <what was decided, one or two sentences>
- **Why:** <the constraint, incident or tradeoff>
- **Scope:** <files or subsystems this applies to>
- **Evidence:** <commit, PR, issue, or two independent signals>
- **Status:** active | superseded by <heading>
```

## 2026-11-02 — One standard-library graph builder for both outputs

- **Decision:** `galaxy_graph.py` uses only the standard library, opens databases read-only, and
  is the single source of the graph for the dashboard route and the static exporter.
- **Why:** Staying dependency-free is what lets the two share it: the exporter runs outside
  Hermes with plain Python.
- **Scope:** `dashboard/galaxy_graph.py`, `dashboard/plugin_api.py`, `export.py`
- **Evidence:** commit dc30ff3; module docstring of `dashboard/galaxy_graph.py`
- **Status:** active

## 2026-11-02 — Load 3d-force-graph from a pinned CDN, vendor three.js core

- **Decision:** 3d-force-graph loads from jsDelivr, pinned by version and Subresource Integrity,
  and is never bundled. three.js core is vendored at the revision 3d-force-graph bundles.
- **Why:** The integrity hash makes the browser refuse any other bytes. Vendoring three.js means
  the glow, disk and starfield need no second CDN.
- **Scope:** `dashboard/dist/`
- **Evidence:** commit dc30ff3; header comment of `dashboard/dist/index.js`; README "Before you
  install"
- **Status:** active for the dashboard tab and static site. It does not apply to
  `desktop/plugin.js`, which bundles both libraries (see "Bundle the Webapp and Desktop tab from
  the same component").

## 2026-11-02 — Ship the tab as a classic dashboard plugin

- **Decision:** The tab is delivered through `dashboard/manifest.json` for the Hermes web
  dashboard.
- **Why:** No rationale was recorded.
- **Scope:** `dashboard/`
- **Evidence:** commit dc30ff3; README "Dashboard tab"
- **Status:** active for the classic dashboard only. The Hermes Webapp and Desktop never load
  this kind of plugin (issue #1) and get `desktop/plugin.js` instead; Hermes marks
  `hermes dashboard` as deprecated.

## 2026-11-05 — Treat every label as untrusted

- **Decision:** Labels are escaped before they reach a 3d-force-graph string tooltip.
- **Why:** The library inserts those strings with `innerHTML`, and labels come from transcripts
  and memory, so a crafted name could run script in the dashboard on hover.
- **Scope:** `dashboard/dist/index.js` (`esc`, `nodeLabel`)
- **Evidence:** commit dde3682
- **Status:** active

## 2026-11-05 — Cache the graph per Hermes home

- **Decision:** The route's cache is keyed by `get_hermes_home()`.
- **Why:** One dashboard can serve several profiles, and must never show one profile's graph for
  another.
- **Scope:** `dashboard/plugin_api.py`
- **Evidence:** commit dde3682
- **Status:** active

## 2026-11-10 — Filter memory in public exports instead of dropping it

- **Decision:** A public export keeps memory entity names by default. `--min-facts` and `--hide`
  trim them, and `--no-memory` removes memory entirely. These are filters, not anonymization:
  `--hide` leaves the agent, the hubs and the totals in place.
- **Why:** Memory is a big part of an agent's galaxy, but names can identify people or clients,
  and most single-fact entities are extraction noise.
- **Scope:** `export.py`, `build()` in `dashboard/galaxy_graph.py`
- **Evidence:** commits 99a3256 and 877ecd1
- **Status:** active

## 2026-11-10 — Key public projects by folder name, never by path

- **Decision:** With `public=True`, project ids and their links use the folder name. `-2` is
  appended to a repeated name until it is unique, so a third one ends in `-2-2`.
- **Why:** Ids carried the full folder path, which the export says it leaves out.
- **Scope:** `build()` in `dashboard/galaxy_graph.py`; the "path leaked" self-checks
- **Evidence:** commit e8c161f
- **Status:** active

## 2026-11-10 — Links to a star exist only on exported sites

- **Decision:** Clicking a star writes its id to the URL hash only when the page sets
  `deepLinks`, which only `standalone/index.html` does. A star with `detail.path` (a project in a
  private export) is never written; the click clears the hash. A link still opens its star as long as
  the id is unchanged.
- **Why:** The dashboard routes its own URLs. A private project's id is its full folder path, which
  a shared link would reveal.
- **Scope:** `dashboard/dist/index.js`, `standalone/index.html`
- **Evidence:** commit e8c161f; comment beside `deepLinks` in `standalone/index.html`; the review on
  NousResearch/hermes-agent#176082
- **Status:** active

## 2026-12-24 — Bundle the Webapp and Desktop tab from the same component

- **Decision:** `desktop/plugin.js` is generated by `desktop-src/build.mjs` and committed,
  unminified. It reuses the component in `dashboard/dist/index.js`, swapping the marked HOST block
  for imports, and bundles 3d-force-graph and three. `ngraph.forcelayout` and `ngraph.graph` are
  aliased to a stub that throws.
- **Why:** The catalog refuses script injection, `import()` and `new Function` there (rule 8) and
  wants source a reviewer can read (rule 17). `ngraph.forcelayout` uses `new Function`, and only
  serves `forceEngine: 'ngraph'`, which the galaxy never selects. `index.js` stays usable with no
  build step.
- **Scope:** `desktop/`, `desktop-src/`, the HOST block in `dashboard/dist/index.js`
- **Evidence:** this change; issue #1; the "desktop surface" check of `hermes plugins validate`
- **Status:** active

## 2026-12-25 — One star per folder, and only days in public exports

- **Decision:** Projects are keyed by the normalized folder: `posixpath.normpath` for POSIX paths
  (case counts; leading `//` is `/`), `ntpath` normpath and normcase for drive-letter and
  `\\server\share` paths (`\\?\` prefixes dropped). Public builds round every `born` down to the start
  of its UTC day, so Replay's cutoff is exclusive. This changed some project ids, mostly in private
  builds, where the id is the whole folder path. An old link opens its star only if the id is the same.
- **Why:** Spellings of one folder became separate stars, and public exports carried the exact
  second each star was first seen, while Replay only needs the day.
- **Scope:** `build()` in `dashboard/galaxy_graph.py`, `nodeShown` in `dashboard/dist/index.js`
- **Evidence:** this change; the review on NousResearch/hermes-agent#176082
- **Status:** active

## 2026-12-25 — Fade unused tool and skill stars

- **Decision:** Fade brightness only: full up to 7 days, faintest at 60. Publish unused ages
  in rough buckets of 0, 14, 30 and 60 days.
- **Why:** Colour identifies the group and size shows usage; rough ages limit activity disclosure.
  Comparing public exports from different days can nevertheless reveal when a star crosses a step,
  allowing its last use to be worked out. Filter finite numeric timestamps in SQL so text, blob
  and infinite values cannot conceal a valid last use. A finite but wrong future time still counts
  as used today.
- **Scope:** `dashboard/galaxy_graph.py`, `dashboard/dist/index.js`, public exports
- **Evidence:** this change
- **Status:** superseded by 2026-12-26 — Remove the four galaxy effects

## 2026-12-25 — Pulse the core with activity by local hour

- **Decision:** The core's halo follows messages per hour of the day, in the local time of the
  machine that builds the graph. Public builds leave `hours` out unless asked (`--active-hours`).
  With reduced motion the halo stands still.
- **Why:** Activity by hour shows when someone works and sleeps, so publishing it is a choice. UTC
  hours would not read as the agent's day. A glow that keeps swelling is the motion that setting
  asks pages to drop.
- **Scope:** `dashboard/galaxy_graph.py`, `export.py`, `dashboard/dist/index.js`, public exports
- **Evidence:** this change
- **Status:** superseded by 2026-12-26 — Remove the four galaxy effects

## 2026-12-25 — Session flights in the graph

- **Decision:** Include flights in private graphs, and public graphs only on request; select the
  latest ten qualifying sessions per channel and serve them with the graph. Mark a flight cut when
  either the 2,000-tool-message or 200-stop limit leaves part of it out; show its retained stop count.
- **Why:** Ordered tool paths can reveal session activity, so publication must be deliberate.
  Per-channel selection keeps quieter channels represented; embedding flights in the graph shares
  the existing cache and works in static exports without a second route.
- **Scope:** `dashboard/galaxy_graph.py`, `export.py`, `dashboard/dist/index.js`
- **Evidence:** this change
- **Status:** superseded by 2026-12-26 — Remove the four galaxy effects

## 2026-12-25 — Count compaction copies once

- **Decision:** Keep the first tool result per session, call id, tool name and finite numeric timestamp;
  keep the first assistant message per session, role, timestamp and tool calls. Message totals use
  session, role, timestamp, call id and tool name. Missing or empty call ids do not identify
  tool copies; without the column no rows are considered copies.
- **Why:** Call ids alone can repeat for real calls. Neither `active` nor `compacted` distinguishes
  work that happened from work that did not, and older databases lack those columns. Copies with a
  new timestamp still count. Copies carried into a new session also count. In-memory temporary tables
  reuse deduplicated tool and skill rows across their queries and avoid sorting message text or other
  unused columns.
- **Scope:** `dashboard/galaxy_graph.py`
- **Evidence:** this change
- **Status:** active

## 2026-12-25 — Burst where a session started sub-agents

- **Decision:** A flight counts the sub-agents started at each delegating stop. Each belongs to the
  session's last assistant message at or before its start, by time and then id, that calls
  `delegate_task`, compaction copies removed. It counts at the first `delegate_task` result after that
  message that carries one of the message's own call ids; where the message or the database records
  none, at the first `delegate_task` result after it. For a session closed by compaction, only children
  whose `_delegate_from` marker names it count, so its continuation does not; a real child with a
  missing or wrong marker is left out too. Without an `end_reason` column, children are not filtered
  by continuation status, so a continuation can be counted. The counts travel with flights, with no
  flag of their own. A burst draws at most 24 sparks; the number shown is not capped.
- **Why:** The results of background work come before or long after the sub-agent starts, so their
  times put many in the wrong place, and results of several calls can come back in another order than
  the calls. Requiring a result after the message covers models that give every call the same id.
  Every delegating message of the session is read: id order is not time order, so no id says where to
  stop. A count only means something at a stop of a flight, and whoever publishes tool paths decides
  both at once. More sparks would cover the neighbouring stars without saying more; the number is what
  has to be exact.
- **Scope:** `dashboard/galaxy_graph.py`, `dashboard/dist/index.js`, public exports
- **Evidence:** this change
- **Status:** superseded by 2026-12-26 — Remove the four galaxy effects

## 2026-12-26 — Remove the four galaxy effects

- **Decision:** Remove dying stars, the pulsar, session flights and sub-agent bursts; keep the
  compaction count fix. Show the owner a rough version before building a visual effect in full.
- **Why:** The owner tried all four on his galaxy and did not like them. They added code, export
  flags and privacy text to maintain, and had not reached the Hermes catalog.
- **Scope:** `dashboard/galaxy_graph.py`, `dashboard/dist/index.js`, `export.py`, documentation
- **Evidence:** owner feedback; this change
- **Status:** active
