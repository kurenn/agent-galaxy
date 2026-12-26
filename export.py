#!/usr/bin/env python3
"""Export an Agent Galaxy as a static site you can host anywhere.

    python3 export.py --hermes-home ~/.hermes --name my-agent --out galaxy-site

Writes index.html, index.js, three.core.min.js and graph.json to --out. Serve that
directory over HTTP (the page fetches graph.json, which file:// blocks).

The export is public by default: memory fact text, full project paths and activity by
hour are left out (--active-hours puts the last back, so the core pulses). Tool, skill,
project, channel and memory-entity *names* and all counts are included. Entity names can
name people and clients: --min-facts N keeps only entities with at least N facts (which
also drops most noise), --hide "a,b" drops stars by name (any kind) and warns about names
it did not find, and --no-memory leaves memory out entirely.
--private keeps fact text, paths, activity by hour, and flight session titles and start times,
for a page behind your own auth.
--flights includes ordered tool paths in a public export, with how many sub-agents each delegating
stop started; private exports include them already.
Standard library only; reads the Hermes databases read-only and never writes them.
"""
import argparse
import html
import json
import os
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "dashboard"))
import galaxy_graph  # noqa: E402  (after the path insert above)


def main():
    p = argparse.ArgumentParser(description="Export an Agent Galaxy as a static site.")
    p.add_argument("--hermes-home", default=os.environ.get("HERMES_HOME", "~/.hermes"),
                   help="the agent's Hermes home (default: $HERMES_HOME or ~/.hermes)")
    p.add_argument("--name", default="Hermes", help="agent name shown at the galaxy's core")
    p.add_argument("--out", default="galaxy-site", help="output directory (default: galaxy-site)")
    p.add_argument("--private", action="store_true", help="also include memory fact text, full project paths, and flight session titles and start times")
    p.add_argument("--active-hours", action="store_true", help="also include activity by hour, so the core pulses (--private has it already)")
    p.add_argument("--flights", action="store_true", help="include ordered tool paths and sub-agent counts (--private includes flights already)")
    p.add_argument("--no-memory", action="store_true", help="leave memory out entirely (entity names can name people)")
    p.add_argument("--min-facts", type=int, default=1, metavar="N", help="only memory entities with at least N facts (default 1)")
    p.add_argument("--hide", default="", metavar="NAMES", help="comma-separated star names to leave out, any kind")
    a = p.parse_args()

    home = Path(a.hermes_home).expanduser()
    if not (home / "state.db").exists():
        sys.exit(f"export.py: no state.db in {home}; point --hermes-home at a Hermes home")

    if a.private and a.no_memory:
        sys.exit("export.py: --private and --no-memory contradict each other; pick one")
    unmatched = []
    graph = galaxy_graph.build(home, a.name, public=not a.private, memory=not a.no_memory,
                               min_facts=a.min_facts, hide=a.hide.split(","), unmatched=unmatched,
                               active_hours=a.active_hours, flights=a.flights)
    if unmatched:
        print(f"export.py: warning: --hide found no star it can leave out for: {', '.join(map(repr, unmatched))}",
              file=sys.stderr)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "graph.json").write_text(json.dumps(graph), encoding="utf-8")
    for f in ("index.js", "three.core.min.js"):
        shutil.copy2(HERE / "dashboard" / "dist" / f, out / f)
    page = (HERE / "standalone" / "index.html").read_text(encoding="utf-8")
    (out / "index.html").write_text(page.replace("__AGENT_NAME__", html.escape(a.name)), encoding="utf-8")

    print(f"wrote {out}/ ({len(graph['nodes'])} stars, {len(graph['links'])} links, "
          f"{'PRIVATE: includes memory text, paths and session titles' if a.private else 'public, no memory' if a.no_memory else 'public: no memory text or paths, but entity names'})")
    print(f"preview: python3 -m http.server -d {out} 8000")


if __name__ == "__main__":
    main()
