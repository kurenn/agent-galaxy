# Agent Galaxy

A Hermes plugin that draws an agent's tools, skills, memory, projects and channels as an
interactive 3D galaxy. One graph builder and one front-end file serve three outputs: a tab in the
Hermes Webapp and Desktop, a tab in the classic web dashboard, and a static site exported with
`export.py`.

## Stack and entry points

- Python, standard library only, except `dashboard/plugin_api.py`, which imports FastAPI and
  `hermes_cli.config` from the Hermes process that loads it.
- Plain browser JavaScript; only the Webapp and Desktop bundle has a build. React comes from the
  host page.
- `dashboard/galaxy_graph.py`: `build()` reads the Hermes databases and returns the graph. Every
  output uses it.
- `dashboard/plugin_api.py`: `GET /api/plugins/agent-galaxy/graph`, cached for two minutes per
  Hermes home.
- `dashboard/dist/index.js`: the whole front end. **It is hand-written source, not build output**,
  despite the `dist/` folder. Edit it directly. The dashboard and static site load it as is;
  rebuild `desktop/plugin.js` after every edit.
- `desktop/plugin.js`: the Webapp and Desktop tab, generated and committed. Never edit it. Its
  sources are in `desktop-src/`. A new SDK use in `index.js` also goes in `desktop-src/host.js`,
  and a new three.js name in `desktop-src/libs.js`.
- `dashboard/dist/three.core.min.js`: vendored three.js r186, unmodified. Never edit it.
- `export.py` + `standalone/index.html`: the static site. The page supplies the two globals the
  dashboard normally provides (`__HERMES_PLUGIN_SDK__`, `__HERMES_PLUGINS__`) and the few CSS
  classes `index.js` uses, so a new class or SDK call in `index.js` needs adding there too.
- `plugin.yaml` + `__init__.py`: the plugin manifest and an agent-side `register()` that does
  nothing on purpose.

## Commands

| Task | Command |
|---|---|
| Test the graph builder | `python3 dashboard/galaxy_graph.py` (prints `galaxy_graph: ok`) |
| Check the JavaScript parses | `node --check dashboard/dist/index.js` |
| Rebuild the Webapp and Desktop tab | `cd desktop-src && npm ci --ignore-scripts && npm run build` |
| Validate the plugin | `hermes plugins validate .` |
| Export a site | `python3 export.py --hermes-home ~/.hermes --out galaxy-site` |
| Preview it | `python3 -m http.server -d galaxy-site 8000` |

CI (`.github/workflows/ci.yml`) runs the self-check, the JavaScript parses and a version match on
pull requests and pushes to `main`. It also checks that the desktop bundle holds nothing the
catalog refuses and matches its sources. There is no JavaScript test. The self-check at the bottom
of `galaxy_graph.py` is the only behaviour test, so add cases there for graph changes. Check
front-end changes in a browser, on an exported site and in the Webapp; neither covers the classic
dashboard's own page.

## Conventions

- `galaxy_graph.py` stays standard library only and opens every database with `mode=ro`.
- Node ids are a prefix and a key (`tool:`, `skill:`, `project:`, `entity:`, `channel:`, `hub:`),
  except the core, which is just `agent`. Exported sites put them in shared URLs (except projects in
  a private export, whose id is the folder path), so changing the scheme breaks existing links.
- A new `build()` field that could identify a person, client or path must be left out when
  `public=True`, with a self-check assertion next to the existing "path leaked" ones.
- CDN scripts are pinned by exact version and Subresource Integrity hash. Change both together,
  and keep the vendored three.js on the revision 3d-force-graph bundles.
  `desktop-src/package.json` must pin the same 3d-force-graph version and three.js revision.
- `README.md` documents every export flag, what a public export contains, and what the plugin
  reads and loads. Update it in the same change; the Hermes catalog requires that disclosure.

## Critical paths

- **Public export** (`build(public=True)`, `--hide`, `--min-facts`, `--no-memory`): a mistake here
  publishes private names or paths. Test it with a graph that contains the thing being hidden.
  `--hide` never removes the agent or the hubs, and totals still count what was hidden, so read the
  whole `graph.json` before publishing.
- **Labels are untrusted.** They come from transcripts and memory, and 3d-force-graph inserts
  string tooltips as HTML. Pass every label through `esc()` before it reaches one.
- **The dashboard route returns memory fact text and full folder paths.** It relies on the
  dashboard's login and must never be exposed without it.

## Which Hermes surface shows the tab

The Hermes Webapp and Desktop load `desktop/plugin.js`; the tab is off until the user turns it on.
The classic `hermes dashboard`, which Hermes has deprecated, loads `dashboard/manifest.json`.

## Releasing

- The version is written in both `plugin.yaml` and `dashboard/manifest.json`. Bump both; CI checks that they match.
- Pushing to `main` does not reach catalog users. The Hermes catalog installs the exact commit
  pinned in `plugin-catalog/agent-galaxy.yaml` in `NousResearch/hermes-agent`, and moving that pin
  is a pull request there, with `version` and the `image` URL updated to match. A privacy or
  security fix is not shipped until that pull request merges. Most existing catalog installs
  then get it from Hermes's plugin auto-update (on by default, checked daily). Catalog installs
  held at another `--ref`, or where auto-update is off or waiting for review, need
  `hermes plugins update agent-galaxy`. A Git install pinned with `--ref` refuses updates and has
  to be reinstalled at the new commit.

## Context pointers

- Decisions: `docs/decisions.md`
- Learnings: `docs/dev-loop-learnings/` (format and retrieval in its `README.md`)
