# Agent Galaxy

An interactive 3D galaxy of a [Hermes](https://github.com/NousResearch/hermes-agent) agent: its
tools, skills, memory, projects and channels as glowing stars around the agent's core, with
particles flowing along what the agent actually does — which tool follows which, the tools and
skills each project uses, the channels sessions arrive from.

It runs three ways: as a **Galaxy** page in the Hermes Webapp and Desktop, as a **Galaxy** tab
in the classic web dashboard, or as a **static site** you export and host anywhere.

![Agent Galaxy](docs/banner.png)

Live example: <https://agent.kurenn.dev>

## Webapp and Desktop tab

Install the plugin with one of the commands under [Dashboard tab](#dashboard-tab) and restart the
gateway, so the data route loads. The tab itself starts off: turn **Agent Galaxy** on in
**Capabilities → Plugins** (**Hermes Market → Plugins** in the redesigned interface). Then open
**Galaxy** in the sidebar, or **Open Agent Galaxy** from ⌘K / Ctrl+K.

It draws the agent you are using and starts over when you switch. If it says the galaxy could not
be loaded, enable the plugin for that agent, restart the gateway and press **Retry**.

The tab is loaded from the machine that runs the app, and its data comes from the gateway's
machine: with Desktop on a remote gateway, install the plugin on the gateway's machine and also
install its Desktop half from the app ([Hermes docs](https://hermes-agent.nousresearch.com/docs/developer-guide/desktop-plugin-sdk#one-package-both-sdks)).
In the Webapp the gateway serves the tab too, so installing it there covers both.

## Dashboard tab

The classic web dashboard (`hermes dashboard`) still shows its own tab.

```bash
hermes plugins install agent-galaxy --enable          # from the Hermes plugin catalog
hermes plugins install kurenn/agent-galaxy --enable   # or straight from this repository
```

Then restart the dashboard (or the gateway that serves it); the plugin's backend route only
loads at startup. The tab appears after **Analytics**.

Optionally name the core star (it defaults to the profile name, or "Hermes"):

```bash
hermes config set agent_galaxy.name my-agent
```

Hermes notes that `agent_galaxy.name` is not one of its own keys and saves it anyway; the
plugin reads it.

The data comes from `GET /api/plugins/agent-galaxy/graph`, which sits behind the dashboard's
login like every plugin route. It includes memory fact text and session titles, so treat it as private.

## Static site

```bash
python3 export.py --hermes-home ~/.hermes --name my-agent --out galaxy-site
python3 -m http.server -d galaxy-site 8000   # preview at http://localhost:8000
```

Upload `galaxy-site/` to any static host. It must be served over HTTP(S) — the page fetches
`graph.json`, which browsers block from `file://`. Re-run the export to refresh it.

**What a public export contains:** tool, skill, project, channel and memory-entity *names*
(entity names capped at 48 characters), and all counts. It leaves out memory fact text and
full project paths, and cuts a path inside a memory name to its last folder or file name.
It also leaves out activity by hour unless you add `--active-hours`, which makes the core pulse
there too. That puts `hours` in `graph.json`: for each hour of the day, its messages over the whole
history as a percentage of the busiest hour's. It reveals when the agent is busy, and so can show
when someone works and sleeps.
It also includes the day (not the time) each star was first seen, which Replay uses, and the time
the export was built (`built_at` in `graph.json`). For each tool and skill it also says roughly
how long it has been unused: under 14 days, or at least 14, 30 or 60. Flights are omitted unless
`--flights` is given; that publishes ordered tool paths within individual sessions and their
channels, and how many sub-agents each delegating stop started, though not titles or start times.
Those numbers carry no sub-agent's id, title, time, model or goal; sub-agent sessions are also
flights of the `subagent` channel, like any other session. Flights are listed newest first within
each channel, so their relative order is visible.

`--private` adds the fact text, full paths, exact first-seen times, exact numbers of unused days
and activity by hour (memory names stay capped at 48 characters); it and the dashboard also include
session titles (up to 80 characters) and start times for flights. Only use private exports behind
your own auth. `--flights` does not change a private export.

Read `graph.json` before publishing it — entity names come from your agent's memory and can
name people or clients. `--min-facts 2` keeps only entities with at least two facts, which
also drops most of the noise; `--hide "name,other"` leaves out stars by name, of any kind
(entities, projects, channels, tools, skills); `--no-memory` leaves memory out entirely.

`--hide` ignores case and surrounding spaces, and takes a long memory name either in full or as
the shortened label on the page. It matches whole names only, and splits on commas, so a name
containing a comma cannot be hidden this way. The agent's own name (set with `--name`) and the
five group hubs cannot be hidden. A name that matches nothing is reported on stderr, unless
`--min-facts` had already dropped it; check those before publishing. `--hide` does not change session
titles in a private export.

## What you are looking at

| Star | Size | Source |
|---|---|---|
| core | sessions | the agent |
| tools (cyan) | calls | tool results in `state.db` |
| skills (violet) | loads | `skill_view` calls, top 40 |
| memory (green) | facts | entities in the holographic `memory_store.db` |
| projects (pink) | sessions | session working directories (not `/`, a bare home, or Hermes's own) |
| channels (orange) | sessions | session sources: cli, cron, subagent, api_server… |

Hermes stores some messages again when it compacts a long session in place; each counts once here,
unless the copy was saved with a new time. Copies carried into a new session
(`compression.in_place: false`) still count. This also applies to flights and activity by hour.

Tools and skills glow less after seven days without use, reaching their dimmest after 60 days;
colour and size stay the same. Other stars do not fade. Hovering over or clicking a tool or skill
unused for 14 days or more says how long it has been unused, counted to today even during a replay.
A public export has only rough ages (0, 14, 30 or 60 days), so its stars start to dim at 14 days and
can look brighter than their real age, in Replay too.

![The same galaxy 40 days earlier and today: unused tools and skills have dimmed](docs/fading.jpg)

The glow around the core runs through the agent's day every 12 seconds, midnight to midnight: small
and faint at quiet hours, largest and brightest at the busiest. It counts all messages in the whole
history by the local time of the machine that builds the graph, so a server or container set to UTC
shows UTC. Clicking the core names the busiest hour (the first after midnight if several tie). If your
system asks for reduced motion, the glow keeps one size and brightness. A public export has neither
the pulse nor the busiest hour unless it was made with `--active-hours`.

![The core's glow at a quiet hour and at the busiest hour](docs/pulse.jpg)

Animated links: tool → next tool (top 150 sequences), project → its top 6 tools and skills,
channel → project. Static links: memory entities that share a fact, and entities whose name
mentions a project. Pick a galaxy type (elliptical, spiral, barred spiral, ring, irregular)
from the top bar; the choice is remembered per browser.

**Replay** plays the galaxy forming one day at a time, from the first day anything was seen
to today; drag the slider to stop on any day. Each star appears on the day it was first used
(memory entities on the day they were created), at its present size. Fading shows the estimated
age as of each replay day. **Save image** downloads the current view as a PNG.

**Fly a session** sends a comet through the tool stars a session used, in order. For each channel it
lists the ten newest sessions with at least five tool calls, if at least two stops remain in the graph.
A flight covers the session's first 2,000 tool results and at most 200 stops; repeats in a row are
one stop, and hidden tools are skipped. When either limit leaves something out, the counter says so, for
example "12 of the first 200". With reduced motion there is no glide and no tail: the light stays on
each star for 0.6 seconds. Public exports have flights only with `--flights`; private views also show
session titles and local start dates.

![A comet flying between two tools](docs/comet.jpg)

Where the session started sub-agents, the `delegate_task` star bursts as the comet reaches it: one
spark per sub-agent, up to 24, flying out and fading over 1.2 seconds. The counter says how many,
for example "3 sub-agents", with the full number when there are more than 24. A sub-agent belongs to
the session's last `delegate_task` call made at or before its start, and counts at that call's own
result, matched by its call id; where the call or the database records no id, at the first
`delegate_task` result after the call. Calls made in one message count together, at the first of
their results. A sub-agent is left out if there is no such call or result, if that result is beyond
the flight's limits above, or if the database does not record which session started it. Hiding
`delegate_task` or the `subagent` channel with `--hide` removes every burst. With reduced motion
there are no sparks, only the number.

When compaction closes a session and continues it in a new one, the new one is not counted as a
sub-agent: for a session closed that way, only sub-agents that Hermes marked as started by it count,
so one without that mark, or with a wrong one, is left out. A database that does not record why
sessions ended cannot tell them apart, and there such a continuation can still be counted.

![Red sparks flying out from the delegate_task star](docs/supernova.jpg)

On an exported site, clicking a star puts it in the URL, so a link like
`https://your-site/#skill:github-pr-workflow` opens with that star in view. Projects are keyed
by folder name in a public export (`#project:my-app`), never by path. In a private export, projects
get no link, because their id is the folder path.

## How it works

- `plugin.yaml` + `__init__.py` make it an installable Hermes plugin under the name
  `agent-galaxy`, whatever the repository is called. The agent-side `register()` does nothing.
- `dashboard/galaxy_graph.py` builds the graph. Standard library only; opens every database
  read-only (`mode=ro`) and never writes.
- `dashboard/plugin_api.py` serves it to the dashboard, Webapp and Desktop, cached for two
  minutes.
- `dashboard/dist/index.js` draws it with [3d-force-graph](https://github.com/vasturiano/3d-force-graph)
  1.80.1, loaded from jsDelivr pinned by Subresource Integrity, plus three.js r186's core
  (`dist/three.core.min.js`, vendored, MIT) for the glow, stardust and starfield.
- `export.py` + `standalone/index.html` wrap the same `index.js` in a page that supplies the
  two globals the dashboard normally provides.
- `desktop/plugin.js` is the Webapp and Desktop tab. It is generated from the same `index.js`
  plus `desktop-src/`, with 3d-force-graph and three.js bundled, and committed unminified so it
  can be read. `desktop-src/build.mjs` replaces the part of `index.js` that reads page globals and
  loads from the CDN, drops a line in three-render-objects that puts the scene on `window`, and
  swaps the unused `ngraph` layout engine, which builds code from strings, for a stub.

To rebuild it after changing `index.js`, `desktop-src/` or a pinned version (CI fails when the
committed file is not what the sources build):

```bash
cd desktop-src
npm ci --ignore-scripts
npm run build
```

Large histories make the first graph build after a restart slow (seconds) while SQLite reads
`state.db` from disk; it is cached afterwards.

## Before you install

- **Reads outside its own data:** `state.db` (sessions, including titles, and messages) and the holographic
  memory store `memory_store.db` in your Hermes home, read-only; the plugin never writes.
- **Network:** the dashboard tab and the static page load 3d-force-graph 1.80.1 from
  `cdn.jsdelivr.net`, pinned by Subresource Integrity, so the browser refuses any other bytes.
  The static page also loads React 18.3.1 from jsDelivr the same way. The Webapp and Desktop tab
  bundles its libraries and makes no CDN request; it only calls the plugin's own route on your
  gateway. The Python side makes no network calls.
- **No** agent tools, hooks or middleware, shell commands, background processes, stored
  credentials or telemetry.

## License

MIT — see [LICENSE](LICENSE). `dashboard/dist/three.core.min.js` is three.js (MIT, © three.js
authors), redistributed unmodified with its license header.

`desktop/plugin.js` also redistributes these packages (versions locked in
`desktop-src/package-lock.json`). The full text of each license is at the end of that file:

- **MIT:** 3d-force-graph, three-forcegraph, three-render-objects, three, float-tooltip, kapsule,
  accessor-fn, index-array-by, data-bind-mapper, d3-force-3d, d3-binarytree, d3-octree,
  @tweenjs/tween.js, tinycolor2, polished, preact, lodash-es, @babel/runtime
- **ISC:** d3-array, d3-color, d3-dispatch, d3-interpolate, d3-quadtree, d3-scale,
  d3-scale-chromatic, d3-selection, d3-timer
- **MPL-2.0 or Apache-2.0** (used here under Apache-2.0): DOMPurify
