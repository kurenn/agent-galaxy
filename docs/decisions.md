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
- **Status:** active for the dashboard tab and static site. It cannot carry over to a
  `desktop/plugin.js`: the Hermes catalog's admission rule 8 refuses script-tag injection there,
  and any `import()` except `@hermes/plugin-sdk` and `react`, so both libraries would have to be
  bundled into that file.

## 2026-11-02 — Ship the tab as a classic dashboard plugin

- **Decision:** The tab is delivered through `dashboard/manifest.json` for the Hermes web
  dashboard.
- **Why:** No rationale was recorded.
- **Scope:** `dashboard/`
- **Evidence:** commit dc30ff3; README "Dashboard tab"
- **Status:** active but disputed. Issue #1 reports that the Hermes Webapp and Desktop never load
  this kind of plugin, and Hermes now marks `hermes dashboard` as deprecated. Opening the Webapp
  with the plugin enabled, with and without a `desktop/plugin.js`, would settle it.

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
  `deepLinks`, which only `standalone/index.html` does.
- **Why:** The dashboard routes its own URLs.
- **Scope:** `dashboard/dist/index.js`, `standalone/index.html`
- **Evidence:** commit e8c161f; comment beside `deepLinks` in `standalone/index.html`
- **Status:** active
