"""Agent Galaxy graph builder: one read-only graph of a Hermes agent's tools, skills,
memory, projects and channels, built from its own state databases.

Standard library only, so the dashboard route (plugin_api.py) and the static-site
exporter (export.py) share it. Never writes: every database is opened mode=ro.
"""
import math
import ntpath
import os
import posixpath
import re
import sqlite3
import time
from bisect import bisect_right
from collections import Counter
from pathlib import Path

MAX_SKILLS = 40
MAX_TRANSITIONS = 150
MAX_PER_PROJECT = 6
PUBLIC_IDLE_DAYS = (0, 14, 30, 60)
_LAST_USE = "max(case when typeof(timestamp) in ('integer','real') and timestamp between -1.7976931348623157e308 and 1.7976931348623157e308 then timestamp end)"

# Session working directories that are not projects: nowhere, a bare home, or Hermes itself.
_NOT_PROJECT = re.compile(r"^(/|/root|/home/[^/]+|/Users/[^/]+|/opt/hermes(/.*)?|.*/\.hermes(/.*)?)?$")


_DRIVE = re.compile(r"^[A-Za-z]:")
_WINDOWS = re.compile(r"^(?:[A-Za-z]:|\\\\)")  # a drive letter or \\server\share
_EXTENDED = re.compile(r"^(?:\\\\\?\\|//\?/)(?:(UNC[\\/])|(?=[A-Za-z]:))", re.I)  # \\?\C:\x, \\?\UNC\server\share


def tidy_folder(cwd):
    """*cwd* without doubled or trailing separators, "." or "..", by the rules of the system it
    came from, not the one this runs on. A backslash in a POSIX path is part of a name."""
    cwd = _EXTENDED.sub(lambda m: "\\\\" if m[1] else "", cwd)  # the same folder without the prefix
    if _WINDOWS.match(cwd):
        return ntpath.normpath(cwd).rstrip("\\")
    if cwd.startswith("/"):  # //home/me is /home/me where Hermes runs; normpath would keep both slashes
        cwd = "/" + cwd.lstrip("/")
    return posixpath.normpath(cwd)


def folder_key(cwd):  # one per folder, whatever its spelling: Windows names ignore case
    folder = tidy_folder(cwd)
    return ntpath.normcase(folder) if _WINDOWS.match(folder) else folder


def is_project(cwd):
    if not cwd:
        return False
    folder = folder_key(cwd)
    if _DRIVE.match(folder):  # Windows: the same rules without the drive
        folder = folder[2:].replace("\\", "/")
        if re.match(r"/users/[^/]+$", folder, re.I):
            return False
    return not _NOT_PROJECT.match(folder.rstrip("/") or "/")


def folder_name(cwd):  # either separator on every platform: a whole Windows path must never be a label
    return re.split(r"[\\/]", cwd.rstrip("\\/"))[-1]


# A path written in a memory name: /x, //host/x, ~/x, C:\x, \\host\x or file://[host]/x. Other URLs match
# first, to be kept; `//` straight after a colon is left to them.
_PATH = re.compile(r"""(?<![\w/\\.~)\]}>+#%&*-])(?:(?P<url>(?!file:)[A-Za-z][\w+.-]+://\S*)|(?:file://[^/\s]*)?"""
                   r"""(?:(?:(?<!:)/)?/(?=[^\s/"')\]},;:|])|~(?:[A-Za-z_][\w.-]*)?[\\/]|[A-Za-z]:[\\/]|\\\\(?=\w))\S*)""")


def cut_paths(label):  # public exports: each path keeps only its last folder or file name
    def last(m):
        path = m[0].rstrip("\"'`)]}>,;:.!?*…")  # punctuation after a path is not part of it
        return m[0] if m["url"] else folder_name(path) + m[0][len(path):]

    start = _PATH.match(label.strip())
    if start and not start["url"]:  # a name that begins as a path may hold spaces: all of it is the path
        return folder_name(label.strip())
    return _PATH.sub(last, label)


def _short(name):  # the cap on memory labels
    return name if len(name) <= 48 else name[:47] + "…"


def first_seen(*times):  # the earliest usable one: SQLite keeps text or infinity even in a REAL column
    return min((t for t in times if isinstance(t, (int, float)) and math.isfinite(t)), default=None)


def _ro(home, name):
    path = Path(home) / name
    if not path.exists():
        return None
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    db.text_factory = lambda b: b.decode("utf-8", "replace")  # e.g. a lone surrogate taken out of JSON
    return db


_USABLE_TIME = "typeof(timestamp) in ('integer','real') and timestamp between -1.7976931348623157e308 and 1.7976931348623157e308"


def _unique_messages(columns, kind):
    """A subquery of the rows of one *kind* without compaction's copies; "delegation" takes a session id."""
    call_id = "tool_call_id" if "tool_call_id" in columns else "null as tool_call_id"
    fields = {"tool": "id, session_id, tool_name, timestamp, " + call_id, "assistant": "session_id, timestamp, tool_calls",
              "delegation": "id, timestamp, tool_calls", "message": "timestamp"}[kind]
    source_filter = {"tool": " where role='tool' and tool_name is not null",
                     "assistant": " where role='assistant' and tool_calls like '%skill_view%'",
                     "delegation": " where session_id=? and role='assistant' and tool_calls like '%delegate_task%'",
                     "message": ""}[kind]
    if "tool_call_id" not in columns:
        return "(select " + fields + " from messages" + source_filter + ")"
    keys = {"tool": "session_id, tool_call_id, tool_name, timestamp",
            "assistant": "session_id, role, timestamp, tool_calls",
            "delegation": "session_id, role, timestamp, tool_calls",
            "message": "session_id, role, timestamp, tool_call_id, tool_name"}
    eligible = {"tool": "tool_call_id is not null and tool_call_id != ''", "assistant": "1", "delegation": "1",
                "message": "1"}[kind]
    return ("(select " + fields + " from (select " + fields + ", row_number() over (partition by " + keys[kind] +
            ", case when " + _USABLE_TIME + " and " + eligible + " then null else id end order by id) copy_rank "
            "from messages" + source_filter + ") where copy_rank=1)")


def _by_hour(quarters):
    """Messages in each local hour as a percentage of the busiest, or None without a time."""
    counts = [0] * 24
    # By quarter hour, which every current time zone offset and clock change is a multiple of.
    for quarter, c in quarters:
        if quarter is not None:
            counts[time.localtime(quarter * 900).tm_hour] += c
    peak = max(counts)
    # 100 is the busiest hour's alone: rounding must not tie a quieter one with it, as the panel names the first.
    return [100 if c == peak else min(99, round(100 * c / peak)) for c in counts] if peak else None


# `views`: one row per skill_view call, skill NULL unless it is readable text. History holds truncated
# JSON, and SQLite may run AND terms in any order, so every parse is guarded by CASE. `limit -1` keeps
# `calls` from being inlined into `views`, which would extract each call's arguments three times.
_SKILL_VIEWS = (
    "with calls as (select m.session_id, m.timestamp, case when j.type = 'object' then "
    "case when json_extract(j.value, '$.function.name') = 'skill_view' "
    "then json_extract(j.value, '$.function.arguments') end end args "
    "from {messages} m, json_each(case when json_valid(m.tool_calls) then m.tool_calls else '[]' end) j "
    "limit -1), "
    "views as (select session_id, timestamp, case when json_valid(args) then "
    "case when json_type(args, '$.name') = 'text' then json_extract(args, '$.name') end end skill from calls) ")


# One row for each delegate_task call of one session, with the two places a call keeps its id.
_DELEGATIONS = (
    "select m.timestamp, m.id, "  # json_extract() alone gives an object or array back as text, like an id
    "case json_type(j.value, '$.id') when 'text' then json_extract(j.value, '$.id') end, "
    "case json_type(j.value, '$.call_id') when 'text' then json_extract(j.value, '$.call_id') end "
    "from {messages} m, json_each(case when json_valid(m.tool_calls) then m.tool_calls else '[]' end) j "
    "where typeof(m.id)='integer' and typeof(m.timestamp) in ('integer','real') and m.timestamp between 0 and ? "
    "and case when j.type = 'object' then json_extract(j.value, '$.function.name') end = 'delegate_task'")


def _bursts(state, columns, session_columns, sid, results, now):
    """{stop index: sub-agents started there} for one flight. *columns* are those of messages,
    *session_columns* those of sessions; *results* holds (message id, call id, stop index) of each
    delegate_task result the flight covers, in id order."""
    if not results:
        return {}
    own = ""
    if "end_reason" in session_columns:
        # A session continued by compaction has the closed one as its parent and keeps its source. It also
        # keeps its model_config, so only a sub-agent this session started is marked with this session's id.
        marked = ("case when json_valid(model_config) then json_extract(model_config, '$._delegate_from') end=?1"
                  if "model_config" in session_columns else "0")
        own = f"and (not exists(select 1 from sessions where id=?1 and end_reason='compression') or {marked})"
    starts = [t for t, in state.execute(
        "select started_at from sessions where parent_session_id=?1 and +source='subagent' "  # +: use the parent index
        "and typeof(started_at) in ('integer','real') and started_at between 0 and ?2 " + own, (sid, now))]
    if not starts:
        return {}
    calls = {}  # (time, message id) -> the ids of its delegate_task calls
    for sent, message, *names in state.execute(
            _DELEGATIONS.format(messages=_unique_messages(columns, "delegation")), (sid, now)):
        ids = calls.setdefault((sent, message), set())
        ids.update([n for n in names if n][:1])  # `id`, else `call_id`
    order = sorted(calls)  # by time, not id: what compaction carried forward has new ids
    times = [sent for sent, _ in order]
    owned = Counter(bisect_right(times, started) - 1 for started in starts)
    del owned[-1]  # started before any call
    result_ids = [message for message, _, _ in results]
    counts = Counter()
    for call, started in owned.items():
        wanted = calls[order[call]] if "tool_call_id" in columns else None
        # Only a result after the message: some local models give every call the same id.
        for _, call_id, stop in results[bisect_right(result_ids, order[call][1]):]:
            if not wanted or call_id in wanted:
                counts[stop] += started
                break
    return counts


def build(home, name="Hermes", public=False, memory=True, min_facts=1, hide=(), unmatched=None, active_hours=False, flights=False):
    """The graph for the Hermes home at *home*. *public* drops memory fact text and full
    project paths, for pages published outside the authenticated dashboard. *memory=False*
    leaves memory out entirely: entity names can name people and clients. *min_facts* skips
    memory entities with fewer facts (mostly noise). *hide* drops stars by name, any kind; the
    names that matched nothing are appended to the list *unmatched*, never to the graph.
    Activity by hour shows when someone works and sleeps: a public graph has it only with
    *active_hours*, a private one always. Ordered tool paths can reveal session activity: a
    public graph has flights only with *flights*, a private one always, including titles and times.
    A flight also counts the sub-agents its session started at each delegating stop."""
    now = time.time()
    nodes, links = [], []
    hidden = {h.strip().casefold(): h.strip() for h in hide if h.strip()}
    matched = set()

    def hides(*names):
        found = hidden.keys() & {n.strip().casefold() for n in names}
        matched.update(found)
        return bool(found)

    def node(id_, label, group, count=0, born=None, last=None, **detail):  # born: first seen (None: always); last: last use, unix seconds
        idle = max(0, int((now - last) // 86400)) if last is not None else None
        if public and idle is not None:
            idle = max(n for n in PUBLIC_IDLE_DAYS if n <= idle)
        nodes.append({"id": id_, "label": label, "group": group, "count": count, "born": first_seen(born),
                      "idle": idle, "detail": detail})

    def link(a, b, kind, count=1):
        links.append({"source": a, "target": b, "kind": kind, "count": count})

    stats = {}
    flight_rows = []
    hours = None
    project_by_name = {}
    state = _ro(home, "state.db")
    if state:
        with state:
            columns = {row[1].lower() for row in state.execute("pragma table_info(messages)")}
            state.execute("pragma temp_store=memory")
            state.execute("create temp table tool_messages as select * from " + _unique_messages(columns, "tool"))
            state.execute("create temp table skill_views as " +
                          _SKILL_VIEWS.format(messages=_unique_messages(columns, "assistant")) + "select * from views")
            stats["sessions"] = state.execute("select count(*) from sessions").fetchone()[0]
            messages = _unique_messages(columns, "message")
            if active_hours or not public:
                quarters = state.execute(
                    "select case when typeof(timestamp) in ('integer','real') and timestamp between 0 and ? "
                    "then cast(timestamp / 900 as integer) end quarter, count(*) from " + messages + " group by 1", (now,)
                ).fetchall()
                stats["messages"] = sum(c for _, c in quarters)
                hours = _by_hour(quarters)
            else:
                stats["messages"] = state.execute("select count(*) from " + messages).fetchone()[0]

            tools = state.execute(
                "select tool_name, count(*), min(timestamp), " + _LAST_USE + " from tool_messages "
                "group by 1 order by 2 desc").fetchall()
            stats["tool_calls"] = sum(c for _, c, _, _ in tools)
            node("hub:tools", "Tools", "hub", stats["tool_calls"])
            for tool, c, born, last in tools:
                node(f"tool:{tool}", tool, "tool", c, born, last)
                link("hub:tools", f"tool:{tool}", "member")

            # Which tool follows which, within a session: the agent's action flow.
            for prev, cur, c in state.execute(
                "with t as (select tool_name, lag(tool_name) over (partition by session_id order by id) prev "
                "from tool_messages) "
                "select prev, tool_name, count(*) c from t where prev is not null and prev != tool_name "
                "group by 1, 2 order by c desc limit ?", (MAX_TRANSITIONS,)):
                link(f"tool:{prev}", f"tool:{cur}", "flow", c)

            skills = state.execute(
                "select skill, count(*), min(timestamp), " + _LAST_USE + " from skill_views where skill != '' "
                "group by 1 order by 2 desc limit ?", (MAX_SKILLS,)).fetchall()
            node("hub:skills", "Skills", "hub", sum(c for _, c, _, _ in skills))
            for skill, c, born, last in skills:
                node(f"skill:{skill}", skill, "skill", c, born, last)
                link("hub:skills", f"skill:{skill}", "member")

            # One folder, one star, whatever spellings of it the sessions recorded.
            folders, projects = {}, {}  # recorded cwd -> key; key -> what its spellings add up to
            for cwd, c, tc, born in state.execute(
                    "select cwd, count(*), coalesce(sum(tool_call_count), 0), min(started_at) from sessions "
                    "group by 1 order by 2 desc"):
                if not is_project(cwd):
                    continue
                key = folders[cwd] = folder_key(cwd)
                p = projects.setdefault(key, {"count": 0, "tool_calls": 0, "born": None, "spellings": Counter()})
                p["count"] += c
                p["tool_calls"] += tc
                p["born"] = first_seen(p["born"], born)
                p["spellings"][tidy_folder(cwd)] += c
            node("hub:projects", "Projects", "hub", sum(p["count"] for p in projects.values()))
            for key, p in sorted(projects.items(), key=lambda kp: -kp[1]["count"]):
                path = p["spellings"].most_common(1)[0][0]  # as most sessions wrote it
                folder = folder_name(path)
                node(f"project:{key}", folder, "project", p["count"], p["born"], tool_calls=p["tool_calls"],
                     **({} if public else {"path": path}))
                link("hub:projects", f"project:{key}", "member")
                project_by_name[folder.lower()] = f"project:{key}"

            # Cross links, only where the sessions show a real relationship.
            def top_per_project(rows, prefix, kind):
                merged = Counter()
                for cwd, target, c in rows:
                    if target and cwd in folders:
                        merged[folders[cwd], target] += c
                seen = Counter()
                for (key, target), c in merged.most_common():  # the cap applies to the merged counts
                    if seen[key] < MAX_PER_PROJECT:
                        seen[key] += 1
                        link(f"project:{key}", f"{prefix}:{target}", kind, c)

            top_per_project(state.execute(
                "select s.cwd, m.tool_name, count(*) from tool_messages m join sessions s on s.id = m.session_id "
                "where s.cwd != '' "
                "group by 1, 2 order by 3 desc"), "tool", "uses-tool")
            top_per_project(state.execute(
                "select s.cwd, v.skill, count(*) from skill_views v join sessions s on s.id = v.session_id "
                "where v.skill != '' and s.cwd != '' group by 1, 2 order by 3 desc"), "skill", "uses-skill")

            channels = state.execute(
                "select source, count(*), min(started_at) from sessions group by 1 order by 2 desc").fetchall()
            node("hub:channels", "Channels", "hub", sum(c for _, c, _ in channels))
            for src, c, born in channels:
                node(f"channel:{src}", src, "channel", c, born)
                link("hub:channels", f"channel:{src}", "member")
            runs = Counter()
            for src, cwd, c in state.execute(
                    "select source, cwd, count(*) from sessions where cwd != '' group by 1, 2"):
                if cwd in folders:
                    runs[src, folders[cwd]] += c
            for (src, key), c in runs.items():
                link(f"channel:{src}", f"project:{key}", "runs-in", c)
            if flights or not public:
                state.execute("create index temp.tool_session on tool_messages(session_id, id)")
                session_columns = {row[1].lower() for row in state.execute("pragma table_info(sessions)")}
                title_column = "title" if "title" in session_columns else "null"
                sessions = state.execute(
                    f"select id, source, started_at, {title_column} from (select id, source, started_at, {title_column}, "
                    "row_number() over (partition by source order by started_at desc, id desc) flight_rank "
                    "from sessions where typeof(started_at) in ('integer','real') and started_at between 0 and ? "
                    "and tool_call_count >= 5) where flight_rank <= 10 order by source, started_at desc, flight_rank", (now,)).fetchall()
                for sid, src, started, session_title in sessions:
                    stops, delegated = [], []
                    cut = False
                    rows = state.execute("select tool_name, id, tool_call_id from tool_messages where session_id=? "
                                         "order by id limit 2001", (sid,))
                    for index, (tool, message, call_id) in enumerate(rows):
                        if index == 2000:
                            cut = True
                            break
                        star = f"tool:{tool}"
                        if not stops or stops[-1] != star:
                            if len(stops) == 200:
                                cut = True
                                break
                            stops.append(star)
                        if tool == "delegate_task" and type(message) is int:
                            delegated.append((message, call_id, len(stops) - 1))
                    flight = {"channel": src, "stops": stops}
                    if "parent_session_id" in session_columns:
                        flight["bursts"] = _bursts(state, columns, session_columns, sid, delegated, now)
                    if cut:
                        flight["cut"] = True
                    if not public:
                        flight.update(title=session_title[:80] if isinstance(session_title, str) else None, started=started)
                    flight_rows.append(flight)
        state.close()

    mem = _ro(home, "memory_store.db") if memory else None
    if mem:
        with mem:
            stats["facts"] = mem.execute("select count(*) from facts").fetchone()[0]
            node("hub:memory", "Memory", "hub", stats["facts"])
            facts_by_entity = {}
            for eid, content in mem.execute(
                "select fe.entity_id, f.content from fact_entities fe join facts f using (fact_id) "
                "order by f.trust_score desc"):
                facts_by_entity.setdefault(eid, []).append(content[:200])
            columns = {row[1].lower() for row in mem.execute("pragma table_info(entities)")}
            created = "cast(strftime('%s', created_at) as real)" if "created_at" in columns else "null"  # older stores
            for eid, label, etype, born in mem.execute(f"select entity_id, name, entity_type, {created} from entities"):
                facts = facts_by_entity.get(eid, [])
                private_label, public_label = _short(label), _short(cut_paths(label))  # cut first, then cap
                # The full name, or either label as copied from a page. Checked before min_facts so
                # that a name it already dropped is not reported as unmatched.
                if hides(label, private_label, public_label) or len(facts) < min_facts:
                    continue
                node(f"entity:{eid}", public_label if public else private_label, "memory", len(facts), born, type=etype, **({} if public else {"facts": facts[:5]}))
                link("hub:memory", f"entity:{eid}", "member")
                for word in set(re.findall(r"[\w-]+", label.lower())) & project_by_name.keys():
                    link(f"entity:{eid}", project_by_name[word], "about", len(facts))  # names a project
            # Entities that share a fact are linked: the shape of what it remembers.
            for a, b, c in mem.execute(
                "select x.entity_id, y.entity_id, count(*) from fact_entities x "
                "join fact_entities y on x.fact_id = y.fact_id and x.entity_id < y.entity_id group by 1, 2"):
                link(f"entity:{a}", f"entity:{b}", "shared-fact", c)
        mem.close()

    nodes = [n for n in nodes if n["group"] == "hub" or not hides(n["label"])]
    if unmatched is not None:
        unmatched.extend(typed for key, typed in hidden.items() if key not in matched)
    node("agent", name, "agent", stats.get("sessions", 0), **stats)
    for n in nodes:
        if n["group"] == "hub":
            link("agent", n["id"], "hub", n["count"])
    if public:
        for n in nodes:  # only the day a star was first seen: all that Replay needs
            if n["born"] is not None:
                n["born"] -= n["born"] % 86400
        rename = {}  # project ids are full paths; key them by folder name instead
        for n in nodes:
            if n["group"] == "project":
                new = f"project:{n['label']}"
                while new in rename.values():
                    new += "-2"
                rename[n["id"]] = n["id"] = new
        for l in links:
            l["source"], l["target"] = rename.get(l["source"], l["source"]), rename.get(l["target"], l["target"])
    ids = {n["id"] for n in nodes}
    links = [l for l in links if l["source"] in ids and l["target"] in ids]  # e.g. a skill outside the top 40
    kept_flights = []
    for flight in flight_rows:
        channel = flight["channel"]
        if f"channel:{channel}" not in ids:
            continue
        stops, bursts, found = [], Counter(), flight.pop("bursts", {})
        for index, stop in enumerate(flight["stops"]):
            if stop not in ids:
                continue
            if not stops or stops[-1] != stop:
                stops.append(stop)
            if index in found:  # it follows its stop, and stops merged here add up
                bursts[len(stops) - 1] += found[index]
        if len(stops) >= 2:
            flight["stops"] = stops
            if bursts and "channel:subagent" in ids:  # hiding the channel hides what it started
                flight["bursts"] = [list(burst) for burst in sorted(bursts.items())]
            kept_flights.append(flight)
    return {"nodes": nodes, "links": links, "stats": stats, "built_at": now, **({"hours": hours} if hours else {}),
            **({"flights": kept_flights} if kept_flights else {})}


if __name__ == "__main__":  # self-check: python3 dashboard/galaxy_graph.py
    for cwd in ("/workspace/app", "/home/me/code/app", "/Users/me/dev/app", "/srv/app", "C:\\Users\\me\\app",
                "D:\\work\\app\\", "//srv/app", r"\\?\C:\work\app", r"\\?\UNC\nas\share\app"):
        assert is_project(cwd), cwd
    for cwd in ("", None, "/", "/root", "/home/me", "/home/me/", "/Users/me", "/opt/hermes", "/opt/hermes/x",
                "/home/me/.hermes", "/home/me/.hermes/profiles/a", "C:", "C:\\", "C:\\Users\\me", "c:/users/me/",
                "C:\\Users\\me\\.hermes\\x", "//", "///", "/home//me", "/home/me/./", "/home/me/x/..",
                "C:\\Users\\me\\x\\..", "D:\\x\\.HERMES", "\\\\", "//home/alice", "//home/alice/", "//root",
                r"\\?\C:", r"\\?\C:\Users\me", r"\\?\c:\users\me\\", r"\\?\D:\x\.hermes\y", "//?/C:/Users/me",
                "\\\\?\\UNC\\"):
        assert not is_project(cwd), cwd
    import json
    import tempfile
    with tempfile.TemporaryDirectory() as d:  # a tiny memory store: one rich entity, one noisy, one hidden
        db = sqlite3.connect(Path(d) / "memory_store.db")
        db.executescript(
            "create table facts(fact_id, content, trust_score); create table entities(entity_id, name, entity_type, created_at);"
            "create table fact_entities(fact_id, entity_id);"
            "insert into facts values (1,'a',1),(2,'b',1),(3,'c',1);"
            "insert into entities values (1,'Rich','x','2026-11-01 00:00:00'),(2,'Say hi','x',null),(3,'Secret','x',null);"
            "insert into fact_entities values (1,1),(2,1),(3,2),(1,3),(2,3);")
        db.commit(); db.close()
        label = lambda g: {n["label"] for n in g["nodes"] if n["group"] == "memory"}
        assert label(build(d)) == {"Rich", "Say hi", "Secret"}
        assert label(build(d, min_facts=2)) == {"Rich", "Secret"}
        g = build(d, min_facts=2, hide=["secret"])
        assert label(g) == {"Rich"} and all("entity:3" not in (l["source"], l["target"]) for l in g["links"])
        assert not label(build(d, memory=False))
        assert {n["label"]: n["born"] for n in build(d)["nodes"]}["Rich"] == 1793491200  # 2026-11-01 UTC
        sdb = sqlite3.connect(Path(d) / "state.db")  # one session in a project folder
        sdb.executescript(
            "create table sessions(id, source, cwd, started_at, tool_call_count);"
            "create table messages(id, session_id, role, tool_name, tool_calls, timestamp);"
            "insert into sessions values ('s','cli','/home/me/code/app',1,2);"
            "insert into messages values (1,'s','tool','read',null,5),(2,'s','tool','write',null,9);")
        sdb.commit(); sdb.close()
        g = build(d, public=True)
        assert not any("/" in str(v) for n in g["nodes"] for v in (n["id"], n["label"], *n["detail"].values())), "path leaked"
        assert not any("/" in l["source"] + l["target"] for l in g["links"]), "path leaked in a link"
        assert "flights" not in g, "session flights leaked"
        assert "hours" not in g and "hours" in build(d), "activity hours leaked"
        assert all(n["idle"] is None for n in g["nodes"] if n["group"] not in ("tool", "skill"))
        assert {n["id"]: n["born"] for n in g["nodes"]}["tool:write"] == 0  # public: the day only
        assert {n["id"]: n["born"] for n in build(d)["nodes"]}["tool:write"] == 9

        long = "Margaret Placeholder-Example of Synthetic Consulting Partners"  # over 48 chars
        short = long[:47] + "…"
        db = sqlite3.connect(Path(d) / "memory_store.db")
        db.execute("insert into entities values (4,?,'x',null)", (long,))
        db.execute("insert into entities values (5,'web team','x',null)")
        db.executescript("insert into fact_entities values (1,4),(1,5);")
        db.commit(); db.close()
        assert short in label(build(d)) and long not in json.dumps(build(d))
        for typed in (long, f"  {long.upper()} ", short):
            missed = []
            g = build(d, hide=[typed], unmatched=missed)
            assert short not in label(g) and not missed, typed
            assert long.casefold() not in json.dumps(g).casefold()
        missed = []
        g = build(d, min_facts=2, hide=[long, " Nobody Here ", "tool:read", ""], unmatched=missed)
        assert missed == ["Nobody Here", "tool:read"], missed  # entity 4 exists, under min_facts
        assert "nobody here" not in json.dumps(g).casefold() and long not in json.dumps(g)

        def call(args, tool="skill_view"):
            return {"function": {"name": tool, "arguments": args}}

        good = call('{"name": "good"}')
        bad_rows = [
            json.dumps([call(""), good]),  # empty arguments
            json.dumps([call('{"name": "cut'), good]),  # truncated arguments
            json.dumps([call('{"name": 7}'), call('{"name": ""}'), call("[1]"), good]),  # no usable name
            json.dumps(["skill_view", None, good]),  # entries that are not calls
            '[{"function": {"name": "skill_view"',  # truncated tool_calls
            "skill_view",  # not JSON at all
            json.dumps([good]),
        ]
        sdb = sqlite3.connect(Path(d) / "state.db")
        sdb.executemany("insert into messages values (?,'s','assistant',null,?,20)", enumerate(bad_rows, 10))
        sdb.commit(); sdb.close()
        g = build(d)
        assert {n["label"]: n["count"] for n in g["nodes"] if n["group"] == "skill"} == {"good": 5}
        assert {n["id"]: n["count"] for n in g["nodes"]}["hub:skills"] == 5
        assert [l["count"] for l in g["links"] if l["kind"] == "uses-skill"] == [5]

        sdb = sqlite3.connect(Path(d) / "state.db")  # trailing slashes, one beside the same folder without
        sdb.executescript("insert into sessions values ('t','cli','/home/me/code/app/',2,0),('u','cli','/srv/web/',3,0);")
        sdb.commit(); sdb.close()
        g = build(d)
        assert {n["id"]: n["label"] for n in g["nodes"] if n["group"] == "project"} == {
            "project:/home/me/code/app": "app", "project:/srv/web": "web"}
        assert any(l["kind"] == "about" and l["target"] == "project:/srv/web" for l in g["links"])
        g = build(d, public=True, hide=["app"])
        assert [n["id"] for n in g["nodes"] if n["group"] == "project"] == ["project:web"]
        assert not any("/" in l["source"] + l["target"] for l in g["links"]), "path leaked in a link"

        sdb = sqlite3.connect(Path(d) / "state.db")  # Windows folders, and the bare home above them
        sdb.executemany("insert into sessions values (?,'cli',?,4,0)", [
            ("w", "C:\\Users\\jdoe\\code\\winapp"), ("x", "C:\\Users\\jdoe\\code\\winapp\\"), ("y", "C:\\Users\\jdoe")])
        sdb.executescript("insert into messages values (30,'w','tool','read',null,30),(31,'y','tool','read',null,31);")
        sdb.commit(); sdb.close()
        db = sqlite3.connect(Path(d) / "memory_store.db")
        db.executescript("insert into entities values (6,'winapp team','x',null); insert into fact_entities values (1,6);")
        db.commit(); db.close()
        g = build(d, public=True)
        text = json.dumps(g, ensure_ascii=False)
        assert "\\" not in text and "jdoe" not in text, "Windows path leaked"
        assert [n["label"] for n in g["nodes"] if n["group"] == "project"].count("winapp") == 1
        assert any(l["kind"] == "about" and l["target"].startswith("project:winapp") for l in g["links"])
        assert "winapp" not in {n["label"] for n in build(d, hide=["winapp"])["nodes"]}

        sdb = sqlite3.connect(Path(d) / "state.db")  # text that is not UTF-8, as a lone surrogate comes out of JSON
        sdb.execute("insert into messages values (40,'s','assistant',null,?,40)",
                    (json.dumps([call('{"name": "odd\\ud800"}'), good]),))
        sdb.executescript("insert into messages values (41,'s','tool',cast(x'74eda080' as text),null,41);"
                          "insert into sessions values ('z',cast(x'63eda080' as text),cast(x'2f7372762feda080' as text),5,0);")
        sdb.commit(); sdb.close()
        db = sqlite3.connect(Path(d) / "memory_store.db")
        db.executescript("insert into facts values (9,cast(x'eda080' as text),1);"
                         "insert into entities values (7,cast(x'65eda080' as text),'x',null);"
                         "insert into fact_entities values (9,7);")
        db.commit(); db.close()
        for public in (True, False):
            g = build(d, public=public)
            json.dumps(g, ensure_ascii=False).encode("utf-8")
            skills = {n["label"]: n["count"] for n in g["nodes"] if n["group"] == "skill"}
            assert skills["good"] == 6 and len(skills) == 2, skills

        paths = {  # memory name: its public label
            "/home/alice/secret/project": "project", "/home/alice/secret/project/": "project", "~/code/app": "app",
            "~alice/code/app": "app", r"C:\Users\alice\app": "app", "C:/Users/alice/app/": "app",
            r"\\nas\alice\share": "share", "/home/alice/My Documents/plan": "plan",
            "notes in /home/alice/secret/project today": "notes in project today",
            r"see (C:\Users\alice\app" "\\" r"), then ~/code/tool.": "see (app), then tool.",
            "cwd=/home/alice/app, file:///home/alice/todo.txt": "cwd=app, todo.txt",
            "x" * 30 + " /home/alice/secret/deeper/project": "x" * 30 + " project",  # the cap would cut the path
            "file://localhost/home/alice/private/notes.txt": "notes.txt", "//server/private/notes.txt": "notes.txt",
            "see file://localhost/home/alice/private/notes.txt now": "see notes.txt now",
            "copy (//server/private/notes.txt) here": "copy (notes.txt) here",
        }
        slashed = ["and/or", "kurenn/agent-galaxy", "https://example.com/a/b", "24/7", "C++/CLI", "TCP / IP",
                   "https://example.com/g/-/issues?next=/a", "// note", "**https://example.com/a/b**"]
        names = [*paths, *slashed]
        db = sqlite3.connect(Path(d) / "memory_store.db")
        db.executemany("insert into entities values (?,?,'x',null)", enumerate(names, 100))
        db.executemany("insert into fact_entities values (1,?)", [(i,) for i in range(100, 100 + len(names))])
        db.commit(); db.close()

        def shown(g):
            found = {n["id"]: n["label"] for n in g["nodes"]}
            return {name: found.get(f"entity:{i}") for i, name in enumerate(names, 100)}

        def cap(name):
            return name if len(name) <= 48 else name[:47] + "…"

        g = build(d, public=True)
        assert shown(g) == {**paths, **{n: n for n in slashed}}, shown(g)
        for n in g["nodes"]:
            for v in (n["id"], n["label"], *n["detail"].values()):
                assert n["label"] in slashed or not re.search(r"[\\/]", str(v)), f"path leaked: {v}"
        assert "alice" not in json.dumps(g), "path leaked"
        assert shown(build(d)) == {n: cap(n) for n in names}  # private labels are untouched
        about = {(l["source"], l["target"]) for l in g["links"] if l["kind"] == "about"}
        assert any(a == "entity:102" and b.startswith("project:app") for a, b in about), about  # ~/code/app names app
        for name in (names[8], names[11]):
            for typed in (name, cap(name), cap(paths[name])):
                for public in (True, False):
                    missed = []
                    g = build(d, public=public, hide=[typed], unmatched=missed)
                    assert shown(g)[name] is None and not missed, (typed, public)

    with tempfile.TemporaryDirectory() as d:  # one folder in many spellings, each one a star
        day = 86400
        sessions = [  # source, cwd, started_at, tool_call_count, tools called, skills loaded
            ("cli", "/x/app", 3 * day + 7, 1, {"t1": 5, "t2": 5, "t3": 5, "t4": 5, "t5": 5, "t6": 3, "t7": 2}, 1),
            ("cron", "/x/app/", day + 5, 2, {"t7": 2, "t8": 1}, 2),
            ("cli", "/x//y/../app//", 2 * day, 4, {}, 0),
            ("cli", "/x/./app", None, 0, {}, 0),
            ("cli", "/y/app", 5 * day, 0, {}, 0),  # another folder with the same name, born at midnight
            ("cli", "/y/App", None, 0, {}, 0),  # POSIX case matters
            ("cli", "C:\\Work\\Tool", 4 * day + 9, 1, {"t1": 1}, 0),
            ("cli", "C:\\Work\\Tool\\", 6 * day, 1, {}, 0),
            ("cron", "c:/work/tool/", 4 * day + 2, 1, {"t1": 2}, 0),
            ("cli", "c:\\WORK\\tool", 7 * day, 1, {}, 0),
            ("cli", r"\\NAS\Share\Kit", 8 * day + 1, 0, {}, 0),
            ("cli", r"\\NAS\Share\Kit", 9 * day, 0, {}, 0),
            ("cli", "\\\\nas\\share/kit\\", 8 * day + 2, 0, {}, 0),
            ("cli", "/home/me/x/..", day, 0, {"t1": 9}, 0),  # a bare home: no project
        ]
        sdb = sqlite3.connect(Path(d) / "state.db")
        sdb.executescript(
            "create table sessions(id, source, cwd, started_at, tool_call_count);"
            "create table messages(id integer primary key, session_id, role, tool_name, tool_calls, timestamp);")
        add = "insert into messages(session_id, role, tool_name, tool_calls, timestamp) values (?,?,?,?,?)"
        for i, (source, cwd, started, tool_calls, tools, loads) in enumerate(sessions):
            sdb.execute("insert into sessions values (?,?,?,?,?)", (i, source, cwd, started, tool_calls))
            sdb.executemany(add, [(i, "tool", t, None, day + 3) for t, c in tools.items() for _ in range(c)])
            sdb.executemany(add, [(i, "assistant", None, json.dumps([good]), day + 4)] * loads)
        sdb.commit(); sdb.close()

        def projects(g):
            return {n["id"]: (n["label"], n["count"], n["born"], n["detail"]["tool_calls"], n["detail"].get("path"))
                    for n in g["nodes"] if n["group"] == "project"}

        def between(g, kind, end, id_):
            other = {"source": "target", "target": "source"}[end]
            return {l[other]: l["count"] for l in g["links"] if l["kind"] == kind and l[end] == id_}

        g = build(d)
        assert projects(g) == {
            "project:/x/app": ("app", 4, day + 5, 7, "/x/app"),
            "project:/y/app": ("app", 1, 5 * day, 0, "/y/app"),
            "project:/y/App": ("App", 1, None, 0, "/y/App"),
            "project:c:\\work\\tool": ("Tool", 4, 4 * day + 2, 4, "C:\\Work\\Tool"),  # the most used case
            r"project:\\nas\share\kit": ("Kit", 3, 8 * day + 1, 0, r"\\NAS\Share\Kit"),
        }, projects(g)
        assert {n["id"]: n["count"] for n in g["nodes"]}["hub:projects"] == 13
        keys = [(l["source"], l["target"], l["kind"]) for l in g["links"]]
        assert len(keys) == len(set(keys)), "a link twice"
        # The top 6 are picked from the merged counts: t7 gets in, t6 drops out.
        assert between(g, "uses-tool", "source", "project:/x/app") == {
            "tool:t1": 5, "tool:t2": 5, "tool:t3": 5, "tool:t4": 5, "tool:t5": 5, "tool:t7": 4}
        assert between(g, "uses-tool", "source", "project:c:\\work\\tool") == {"tool:t1": 3}
        assert between(g, "uses-skill", "source", "project:/x/app") == {"skill:good": 3}
        assert between(g, "runs-in", "target", "project:/x/app") == {"channel:cli": 3, "channel:cron": 1}
        assert between(g, "runs-in", "target", "project:c:\\work\\tool") == {"channel:cli": 3, "channel:cron": 1}

        g = build(d, public=True)
        assert {i: v[:2] for i, v in projects(g).items()} == {
            "project:app": ("app", 4), "project:app-2": ("app", 1), "project:App": ("App", 1),
            "project:Tool": ("Tool", 4), "project:Kit": ("Kit", 3)}, projects(g)
        assert not re.search(r"[\\/]", "".join(str(v) for n in g["nodes"] for v in (n["id"], n["label"], *n["detail"].values())))
        assert not re.search(r"[\\/]", "".join(l["source"] + l["target"] for l in g["links"])), "path leaked in a link"
        assert all(n["born"] is None or n["born"] % day == 0 for n in g["nodes"]), "a public time of day"
        assert sorted(v[2] for v in projects(g).values() if v[2] is not None) == [day, 4 * day, 5 * day, 8 * day]

        db = sqlite3.connect(Path(d) / "memory_store.db")  # an older store: entities without created_at
        db.executescript(
            "create table facts(fact_id, content, trust_score); create table entities(entity_id, name, entity_type);"
            "create table fact_entities(fact_id, entity_id);"
            "insert into facts values (1,'a',1); insert into entities values (1,'Old','x'); insert into fact_entities values (1,1);")
        db.commit(); db.close()
        for public in (True, False):
            assert [(n["label"], n["born"]) for n in build(d, public=public)["nodes"] if n["group"] == "memory"] == [("Old", None)]

    with tempfile.TemporaryDirectory() as d:  # prefixes that name no other folder, and times that are no time
        day = 86400
        cwds = ["/x/app", "//x/app", r"C:\x", r"\\?\C:\x", "\\\\?\\c:\\X\\", "//?/C:/x", r"\\srv\share\x",
                r"\\?\UNC\srv\share\x", r"\\?\unc\Srv\Share\x", "//home/alice", r"\\?\C:\Users\alice", r"\\?\C:\y\.hermes"]
        times = [  # source, cwd, started_at: a REAL column takes text, blobs and infinity too
            ("bad", "/t/bad", "bad"), ("mix", "/t/mix", "bad"), ("mix", "/t/mix/", 5 * day + 1),
            ("mix", "/t/mix/.", b"bad"), ("inf", "/t/inf", float("inf"))]
        sdb = sqlite3.connect(Path(d) / "state.db")
        sdb.executescript(
            "create table sessions(id integer primary key, source, cwd, started_at real, tool_call_count);"
            "create table messages(id integer primary key, session_id, role, tool_name, tool_calls, timestamp real);")
        sdb.executemany("insert into sessions(source, cwd, started_at, tool_call_count) values (?,?,?,0)",
                        [("cli", cwd, day) for cwd in cwds] + times)
        sdb.executemany("insert into messages(session_id, role, tool_name, tool_calls, timestamp) values (1,?,?,?,?)", [
            ("tool", "text", None, "bad"), ("tool", "mixed", None, "bad"), ("tool", "mixed", None, day + 7),
            ("assistant", None, json.dumps([good]), "bad")])
        sdb.commit(); sdb.close()
        db = sqlite3.connect(Path(d) / "memory_store.db")
        db.executescript(
            "create table facts(fact_id, content, trust_score); create table entities(entity_id, name, entity_type, created_at);"
            "create table fact_entities(fact_id, entity_id);"
            "insert into facts values (1,'a',1); insert into entities values (1,'Odd','x','bad');"
            "insert into fact_entities values (1,1);")
        db.commit(); db.close()

        g = build(d)
        assert {n["id"]: (n["count"], n["detail"]["path"]) for n in g["nodes"]
                if n["group"] == "project" and not n["id"].startswith("project:/t/")} == {
            "project:/x/app": (2, "/x/app"), "project:c:\\x": (4, r"C:\x"),
            r"project:\\srv\share\x": (3, r"\\srv\share\x")}
        for public in (True, False):
            g = build(d, public=public)
            json.dumps(g, allow_nan=False)
            born = {n["label"] if n["group"] in ("project", "memory") else n["id"]: n["born"] for n in g["nodes"]}
            assert all(b is None or type(b) in (int, float) for b in born.values()), born
            for key in ("tool:text", "skill:good", "bad", "inf", "channel:bad", "channel:inf", "Odd"):
                assert born[key] is None, (key, born[key])
            assert born["tool:mixed"] == (day if public else day + 7)
            assert born["mix"] == born["channel:mix"] == (5 * day if public else 5 * day + 1)
    with tempfile.TemporaryDirectory() as d:
        now = time.time()
        day = 86400
        sdb = sqlite3.connect(Path(d) / "state.db")
        sdb.executescript("create table sessions(id, source, cwd, started_at, tool_call_count);"
                          "create table messages(id integer primary key, session_id, role, tool_name, tool_calls, timestamp);")
        sdb.execute("insert into sessions values (1,'cli','/x/app',?,0)", (now,))
        rows = []
        for name, age in [(str(n), n) for n in (0, 13, 14, 45, 400)] + [("future", -1)]:
            for role in ("tool", "assistant"):
                rows.append((role, name if role == "tool" else None,
                             json.dumps([call(json.dumps({"name": name}))]) if role == "assistant" else None,
                             now - (age + 0.25) * day))
        for name, values in (("mixed", [now - 14.25 * day, "bad", b"bad", float("inf"), None]),
                             ("text", ["bad"]), ("blob", [b"bad"]),
                             ("infinite", [float("inf")]), ("null", [None])):
            for value in values:
                for role in ("tool", "assistant"):
                    rows.append((role, name if role == "tool" else None,
                                 json.dumps([call(json.dumps({"name": name}))]) if role == "assistant" else None, value))
        sdb.executemany("insert into messages(session_id,role,tool_name,tool_calls,timestamp) values (1,?,?,?,?)", rows)
        sdb.commit(); sdb.close()
        for public in (False, True):
            g = build(d, public=public)
            idle = {n["id"]: n["idle"] for n in g["nodes"]}
            for group in ("tool", "skill"):
                for age in (0, 13, 14, 45, 400):
                    expected = max(x for x in (0, 14, 30, 60) if x <= age) if public else age
                    assert idle[f"{group}:{age}"] == expected
                assert idle[f"{group}:future"] == 0
                assert idle[f"{group}:mixed"] == 14
                for name in ("text", "blob", "infinite", "null"):
                    assert idle[f"{group}:{name}"] is None
            assert all(n["idle"] is None for n in g["nodes"] if n["group"] not in ("tool", "skill"))
            assert not public or all(n["idle"] is None or n["idle"] in (0, 14, 30, 60) for n in g["nodes"])

    with tempfile.TemporaryDirectory() as d:  # activity by hour, on the local clock of any time zone
        def at(month, hour, minute):  # month 1 and 7: with and without daylight saving, where there is one
            return time.mktime((2025, month, 15, hour, minute, 0, 0, 0, -1))

        def add(times):
            sdb = sqlite3.connect(Path(d) / "state.db")
            sdb.executemany("insert into messages values (null,'s','user',null,null,?)", [(t,) for t in times])
            sdb.commit(); sdb.close()

        sdb = sqlite3.connect(Path(d) / "state.db")
        sdb.executescript("create table sessions(id, source, cwd, started_at, tool_call_count);"
                          "create table messages(id integer primary key, session_id, role, tool_name, tool_calls, timestamp);")
        sdb.close()
        assert "hours" not in build(d), "an empty history"
        bad = ["bad", "1700000000", b"1700000000", float("inf"), float("-inf"), -1, -1e300, time.time() + 86400, None]
        add(bad)
        for public in (True, False):
            assert "hours" not in build(d, public=public, active_hours=True), "no usable time"
        add([0])  # the first usable time
        assert build(d)["hours"] == [100 * (h == time.localtime(0).tm_hour) for h in range(24)]
        sdb = sqlite3.connect(Path(d) / "state.db")
        sdb.execute("delete from messages where timestamp = 0")
        sdb.commit(); sdb.close()
        add([at(1, 9, 30), at(7, 9, 30), at(1, 9, 0), int(at(7, 9, 59)), at(1, 14, 14), at(7, 14, 31),
             at(1, 14, 46), at(1, 23, 59), at(7, 23, 45), at(7, 0, 0)])
        expected = [0] * 24
        expected[0], expected[9], expected[14], expected[23] = 25, 100, 75, 50
        assert build(d)["hours"] == expected, build(d)["hours"]
        assert build(d, active_hours=True)["hours"] == expected
        assert "hours" not in build(d, public=True), "activity hours leaked"
        assert build(d, public=True, active_hours=True)["hours"] == expected
        sdb = sqlite3.connect(Path(d) / "state.db")
        sdb.execute("delete from messages")
        sdb.commit(); sdb.close()
        add([at(1, 1, 0)] * 200 + [at(1, 2, 0)] * 201 + [at(1, 3, 0)])  # 200/201 rounds to 100
        hours = build(d)["hours"]
        assert hours[1:3] == [99, 100] and hours.count(100) == 1, hours
    with tempfile.TemporaryDirectory() as d:
        db = sqlite3.connect(Path(d) / "state.db")
        db.executescript("create table sessions(id, source, cwd, started_at, tool_call_count);"
                         "create table messages(id integer primary key, session_id, role, tool_name, tool_calls, timestamp);")
        db.execute("insert into sessions values ('session-secret','cli','',1,5)")
        db.executemany("insert into messages(session_id,role,tool_name,timestamp) values ('session-secret','tool',?,1)",
                       [(x,) for x in ("read", "read", "write", "patch", "read")])
        db.commit(); db.close()
        assert build(d)["flights"][0]["stops"] == ["tool:read", "tool:write", "tool:patch", "tool:read"]
        assert build(d, hide=("write",))["flights"][0]["stops"] == ["tool:read", "tool:patch", "tool:read"]
        assert "flights" not in build(d, public=True)
        assert build(d, public=True, flights=True)["flights"][0]["stops"] == ["tool:read", "tool:write", "tool:patch", "tool:read"]
    with tempfile.TemporaryDirectory() as d:  # caps, filtering, titles, ordering and public privacy
        db = sqlite3.connect(Path(d) / "state.db")
        db.executescript("create table sessions(id, source, cwd, started_at, tool_call_count, title);"
                         "create table messages(id integer primary key, session_id, role, tool_name, tool_calls, timestamp);")
        for i in range(12):
            sid = "secret-session-%d" % i
            db.execute("insert into sessions values (?, ?, ?, ?, ?, ?)", (sid, "cli", "", i + 1, 500, "secret title " + "x" * 100))
            seq = ["a", "a", "b", "a"] if i != 11 else ["a", "a", "b"] * 210
            db.executemany("insert into messages(session_id,role,tool_name,timestamp) values (?, ?, ?, ?)",
                           [(sid, "tool", name, 1) for name in seq])
        db.execute("insert into sessions values (?, ?, ?, ?, ?, ?)", ("few-calls", "cli", "", 13, 4, "few"))
        db.execute("insert into sessions values (?, ?, ?, ?, ?, ?)", ("limit-test", "api", "", 12, 2100, None))
        db.executemany("insert into messages(session_id,role,tool_name,timestamp) values (?, ?, ?, ?)",
                       [("limit-test", "tool", "a", 1)] * 2000 + [("limit-test", "tool", "b", 1)])
        for sid, started in [("bad", "123"), ("negative", -1), ("infinity", float("inf")), ("future", time.time() + 10000)]:
            db.execute("insert into sessions values (?, ?, ?, ?, ?, ?)", (sid, "cli", "", started, 5, sid))
        db.execute("alter table sessions add column rank")
        db.execute("update sessions set rank=999")  # not the window's rank
        db.commit(); db.close()
        private = build(d)
        assert len(private["flights"]) == 10
        assert [f["started"] for f in private["flights"]] == list(range(12, 2, -1))
        assert len(private["flights"][0]["title"]) == 80 and len(private["flights"][0]["stops"]) == 200
        assert private["flights"][0]["cut"] is True
        assert private["flights"][1]["stops"] == ["tool:a", "tool:b", "tool:a"]
        assert "cut" not in private["flights"][1]
        public = build(d, public=True, flights=True)
        assert all(set(f) <= {"channel", "stops", "cut"} for f in public["flights"])
        assert "secret-session" not in json.dumps(public) and "secret title" not in json.dumps(public)
        assert "flights" not in build(d, public=True)
        assert "flights" not in build(d, hide=("a", "b"))
        assert "flights" not in build(d, hide=("cli",))
    with tempfile.TemporaryDirectory() as d:  # both limits and filtering a cut flight
        db = sqlite3.connect(Path(d) / "state.db")
        db.executescript("create table sessions(id, source, cwd, started_at, tool_call_count);"
                         "create table messages(id integer primary key, session_id, role, tool_name, tool_calls, timestamp);")
        cases = {
            "over": ["patch"] + ["terminal"] * 1500 + ["browser"] * 900 + ["email"],
            "exact": ["patch"] + ["terminal"] * 1500 + ["browser"] * 499,
            "repeats": ["tool%d" % i for i in range(200)] + ["tool199"] * 10,
        }
        for channel, tools in cases.items():
            db.execute("insert into sessions values (?, ?, '', 1, ?)", (channel, channel, len(tools)))
            db.executemany("insert into messages(session_id,role,tool_name,timestamp) values (?, 'tool', ?, 1)",
                           [(channel, tool) for tool in tools])
        db.commit(); db.close()
        by_channel = {f["channel"]: f for f in build(d)["flights"]}
        assert by_channel["over"]["stops"] == ["tool:patch", "tool:terminal", "tool:browser"]
        assert by_channel["over"].get("cut") is True, "more than 2000 tool messages must be cut"
        assert "cut" not in by_channel["exact"], "exactly 2000 tool messages is complete"
        assert len(by_channel["repeats"]["stops"]) == 200 and "cut" not in by_channel["repeats"]
        hidden = {f["channel"]: f for f in build(d, hide=("terminal",))["flights"]}
        assert hidden["over"]["stops"] == ["tool:patch", "tool:browser"] and hidden["over"]["cut"] is True
    with tempfile.TemporaryDirectory() as d:  # compaction copies, including the flight limits
        db = sqlite3.connect(Path(d) / "state.db")
        db.executescript("create table sessions(id, source, cwd, started_at, tool_call_count);"
                         "create table messages(id integer primary key, session_id, role, tool_name, tool_calls, timestamp, tool_call_id);")
        db.execute("insert into sessions values ('s','cli','/x/app',1,10)")
        skill = json.dumps([call("{\"name\":\"copied\"}")])
        rows = [("s","tool","a",None,3600,"constant"), ("s","tool","b",None,3601,"constant"),
                ("s","tool","a",None,3601,"constant"), ("s","tool","a",None,3602,None),
                ("s","tool","a",None,3602,None), ("s","tool","b",None,3603,""),
                ("s","tool","b",None,3603,""), ("s","assistant",None,skill,3604,None),
                ("s","user",None,None,7200,None), ("s","tool","b",None,3605,"constant")]
        insert = "insert into messages(session_id,role,tool_name,tool_calls,timestamp,tool_call_id) values (?,?,?,?,?,?)"
        db.executemany(insert, rows)
        db.executemany(insert, rows[:3] + rows[:3] + [rows[7], rows[8]])
        db.commit(); db.close()
        before = (Path(d) / "state.db").read_bytes()
        g = build(d)
        assert (Path(d) / "state.db").read_bytes() == before
        assert g["stats"]["messages"] == 8, g["stats"]
        assert g["stats"]["tool_calls"] == 8, g["stats"]
        assert {n["id"]: n["count"] for n in g["nodes"]}["skill:copied"] == 1
        assert {l["target"]: l["count"] for l in g["links"] if l["kind"] == "uses-tool"} == {"tool:a": 4, "tool:b": 4}
        assert [(l["source"], l["target"], l["count"]) for l in g["links"] if l["kind"] == "flow"] == [
            ("tool:a", "tool:b", 2), ("tool:b", "tool:a", 1)]
        assert g["flights"][0]["stops"] == ["tool:a", "tool:b", "tool:a", "tool:b"]
        assert g["hours"][time.localtime(7200).tm_hour] == 14
        db = sqlite3.connect(Path(d) / "state.db")
        for sid, n in [("exact", 2000), ("over", 2001)]:
            db.execute("insert into sessions values (?, ?, \"/x/app\", 1, ?)", (sid, sid, n))
            batch = [(sid, "tool", "b" if i == 0 else "a", None, 10000 + i, "same") for i in range(n)]
            db.executemany(insert, batch)
            db.executemany(insert, batch[:100])
        db.commit(); db.close()
        flights = {f["channel"]: f for f in build(d)["flights"]}
        assert "cut" not in flights["exact"] and flights["exact"]["stops"] == ["tool:b", "tool:a"]
        assert flights["over"]["cut"] is True
    with sqlite3.connect(":memory:") as db:  # bad timestamps and absent call ids
        db.execute("create table messages(id integer primary key, session_id, role, tool_name, tool_calls, timestamp, tool_call_id)")
        rows = [("s", "tool", "a", None, t, "id") for t in (None, None, "bad", "bad", float("inf"), float("inf"), 1, 1, 2)]
        rows += [("s", "assistant", None, "[\"skill_view\"]", t, None) for t in (None, None, "bad", "bad", float("inf"), float("inf"), 1, 1)]
        db.executemany("insert into messages(session_id,role,tool_name,tool_calls,timestamp,tool_call_id) values (?,?,?,?,?,?)", rows)
        columns = {r[1] for r in db.execute("pragma table_info(messages)")}
        assert db.execute("select count(*) from " + _unique_messages(columns, "tool")).fetchone()[0] == 8
        assert db.execute("select count(*) from " + _unique_messages(columns, "assistant")).fetchone()[0] == 7
        assert db.execute("select count(*) from " + _unique_messages(columns, "message")).fetchone()[0] == 15
        assert db.execute("select count(*) from " + _unique_messages(columns - {"tool_call_id"}, "tool")).fetchone()[0] == 9
        assert db.execute("select count(*) from " + _unique_messages(columns - {"tool_call_id"}, "assistant")).fetchone()[0] == 8
        assert db.execute("select count(*) from " + _unique_messages(columns - {"tool_call_id"}, "message")).fetchone()[0] == 17
    with tempfile.TemporaryDirectory() as d:  # sub-agents: a count at the stop where each was started
        def history(parents, children, ids=True):
            (Path(d) / "state.db").unlink(missing_ok=True)
            db = sqlite3.connect(Path(d) / "state.db")
            db.executescript(
                "create table sessions(id, source, cwd, started_at, tool_call_count, title, parent_session_id);"
                "create table messages(id integer primary key, session_id, role, tool_name, tool_calls, timestamp,"
                " content, tool_call_id);")
            # An event: "tool", done(...) for a result with a call id, or (time, tool_calls) of an assistant message.
            for sid, events in parents.items():
                db.execute("insert into sessions values (?,?,'',1,5,null,null)", (sid, sid))
                db.executemany(
                    "insert into messages(session_id,role,tool_name,tool_calls,timestamp,content,tool_call_id)"
                    " values (?,?,?,?,?,?,?)",
                    [(sid, "tool", e, None, 1, None, None) if isinstance(e, str) else
                     (sid, "tool", e[0], None, e[2], None, e[1]) if isinstance(e, list) else
                     (sid, "assistant", None, e[1], e[0], "delegate_task", None) for e in events])
            if not ids:
                db.execute("alter table messages drop column tool_call_id")
            for i, (parent, started) in enumerate(children):
                db.execute("insert into sessions values (?,'subagent','',?,0,?,?)",
                           (f"child-id-{i}", started, f"child title {i}", parent))
            db.commit(); db.close()

        def flown(**options):
            return {f["channel"]: f for f in build(d, **options).get("flights", [])}

        def bursts(**options):
            return {channel: f["bursts"] for channel, f in flown(**options).items() if "bursts" in f}

        def delegate(at, *ids):  # one message; an id that is a dict gives the call's id fields as they are
            fields = [i if isinstance(i, dict) else {"id": i} for i in ids] or [{}]
            return at, json.dumps([dict(call("{}", "delegate_task"), **f) for f in fields])

        def done(call_id, at, tool="delegate_task"):
            return [tool, call_id, at]

        mention = json.dumps([call('{"command": "grep delegate_task"}', "terminal")])
        history({"p": ["read", delegate(100), "delegate_task", "write",
                       delegate(200), "delegate_task", "patch",
                       delegate(9000), "delegate_task", "read", (9500, mention), (9500, None), "email",
                       delegate(9700), "delegate_task"]},
                [("p", 102), ("p", 103), ("p", 104),  # after their result, as background work starts
                 ("p", 201), ("p", 9600),  # the mention at 9500 is no call: this belongs to 9000
                 ("p", 50), ("nobody", 102)])
        for public in (True, False):
            assert bursts(public=public, flights=True) == {"p": [[1, 3], [3, 1], [5, 1]]}, bursts(public=public, flights=True)
        assert [flown()["p"]["stops"][i] for i in (1, 3, 5)] == ["tool:delegate_task"] * 3
        history({"p": ["read", delegate(100), "delegate_task", "write"]}, [("p", 101)])
        assert bursts() == {"p": [[1, 1]]}
        db = sqlite3.connect(Path(d) / "state.db")
        db.execute("update messages set timestamp = 7300 where role = 'tool'")  # a result hours after the start
        db.commit(); db.close()
        assert bursts() == {"p": [[1, 1]]}
        g = build(d, public=True)
        assert "flights" not in g and not re.search("child.id|child title", json.dumps(g))
        for public in (True, False):
            g = build(d, public=public, flights=True)
            assert not re.search("child.id|child title", json.dumps(g))
        assert set(build(d, public=True, flights=True)["flights"][0]) == {"channel", "stops", "bursts"}

        two = ["x", delegate(10), "delegate_task", "read", delegate(20), "delegate_task", "write",
               delegate(30), "delegate_task"]
        history({"p": two}, [("p", 11), ("p", 12), ("p", 21)] + [("p", 31)] * 4)
        assert bursts() == {"p": [[1, 2], [3, 1], [5, 4]]}
        assert bursts(hide=["read"]) == {"p": [[1, 3], [3, 4]]}, bursts(hide=["read"])
        assert bursts(hide=["x"]) == {"p": [[0, 2], [2, 1], [4, 4]]}
        for hidden in ("delegate_task", "subagent"):
            assert flown(hide=[hidden]) and not bursts(hide=[hidden]), hidden
            assert not bursts(public=True, flights=True, hide=[hidden]), hidden

        # Beyond a limit, or with no result yet, a sub-agent is left out: never moved to an earlier call.
        early = [delegate(10), "delegate_task"]
        late = [delegate(20), "delegate_task"]
        history({"rows": early + ["a"] * 1999 + late,
                 "straddle": early + ["a"] * 1998 + [delegate(20), "a", "delegate_task"],
                 "stops": early + ["a", "b"] * 99 + ["a"] + late,
                 "exact": early + ["a", "b"] * 99 + late,
                 "running": early + ["a", delegate(20)]},
                [(sid, at) for sid in ("rows", "straddle", "stops", "exact", "running") for at in (11, 21)])
        assert bursts() == {"rows": [[0, 1]], "straddle": [[0, 1]], "stops": [[0, 1]],
                            "exact": [[0, 1], [199, 1]], "running": [[0, 1]]}, bursts()

        # Odd values in the columns read here add nothing and break nothing.
        call_json = delegate(0)[1]
        history({"p": ["read", delegate(10), "delegate_task", (20, call_json[:-3]), (20, "delegate_task"),
                       (20, b"delegate_task"), (20, 7), (20, '["delegate_task", null, {"function": "delegate_task"}]'),
                       ("bad", call_json), (None, call_json), (float("inf"), call_json), (b"1", call_json),
                       "delegate_task", "write"]},
                [("p", t) for t in (11, "21", b"21", float("inf"), float("-inf"), -1, None, time.time() + 10000)]
                + [(parent, 11) for parent in (None, b"p", 1, 1.5, float("inf"), "P")])
        db = sqlite3.connect(Path(d) / "state.db")
        db.execute("insert into sessions values ('other','cli','',11,0,null,'p')")  # continued, not delegated
        db.execute("insert into sessions values ('odd',cast(x'73eda080' as text),'',11,0,null,cast(x'70eda080' as text))")
        db.commit(); db.close()
        for public in (True, False):
            g = build(d, public=public, flights=True)
            json.dumps(g, allow_nan=False)
            assert g["flights"][0]["bursts"] == [[1, 1]], g["flights"]
        db = sqlite3.connect(Path(d) / "state.db")  # an older store: no parent_session_id
        db.execute("alter table sessions rename column parent_session_id to unused")
        db.commit(); db.close()
        assert flown() and not bursts()

        def placed(events, *started, **options):
            history({"p": events}, [("p", t) for t in started], **options)
            return bursts().get("p")

        # Compaction stores a stretch again, with new ids and the old times.
        stretch = [delegate(10, "a"), done("a", 11), done("w", 13, "write"), delegate(20, "b"), done("b", 21)]
        later = [done("r", 29, "read"), delegate(30, "c"), done("c", 31)]
        for times in (1, 2, 3):  # as stored, copied once, copied twice
            got = placed(["read"] + stretch * times + later, 12, 14, 22, 25, 32)
            assert got == [[1, 2], [3, 2], [5, 1]], (times, got)
        # Id order is not time order: here the earlier call's rows were stored after the later one's.
        stored_late = ["x", delegate(20, "b"), done("b", 21), "read", delegate(10, "a"), done("a", 11)]
        assert placed(stored_late, 12, 13, 22) == [[1, 1], [3, 2]]
        # Results in the opposite order: each call's own id says which is which.
        crossed = ["x", delegate(10, "a"), delegate(20, "b"), done("b", 21), "read", done("a", 22)]
        assert placed(crossed, 11, 12, 23) == [[1, 1], [3, 2]]
        assert placed(crossed, 11, 12, 23, ids=False) == [[1, 3]]  # no tool_call_id: the first result after
        # One message with two calls: the first result of either, whichever id is listed first.
        for named in (("a", "b"), ("b", "a"), ({"call_id": "b"}, {"id": "a", "call_id": "z"})):
            pair = ["x", delegate(5, "z"), delegate(10, *named), done("z", 6), "read", done("b", 11), "write",
                    done("a", 12)]
            assert placed(pair, 10, 11, 12) == [[3, 3]], named
        # The same id on every call, as some local models give: only a result after the message counts.
        same = [delegate(10, "k"), done("k", 11), "read", delegate(20, "k"), done("k", 21)]
        assert placed(["x"] + same + same, 12, 22, 22) == [[1, 1], [3, 2]]  # copied too
        assert placed(["x"] + same, 12, 22, 22, ids=False) == [[1, 1], [3, 2]]
        # No result with the call's id: left out, not moved to another call's. No id in the message: the first after.
        assert placed(["x", delegate(10, "a"), delegate(20, "b"), done("b", 21)], 11, 21) == [[1, 1]]
        assert placed(["x", delegate(10, "a"), done(b"a", 11)], 11) is None
        for named in ((), ("",), (5,)):
            assert placed(["x", delegate(10, *named), done("a", 11)], 11) == [[1, 1]], named
        # A copy saved with a new time counts as a call of its own, so what started after that time is its.
        original, copy = [delegate(10, "a"), done("a", 11)], delegate(50, "a")
        assert placed(["x"] + original + ["read", copy, done("a", 51)], 12, 60) == [[1, 1], [3, 1]]
        assert placed(["x"] + original + ["read", copy, done("a", 11)], 12, 60) == [[1, 1]]  # no result of its own

        # An id that is not text is no id: `call_id` if that is text, else the first result after the message.
        for odd in ({"x": 1}, [1]):
            assert placed(["x", delegate(10, {"id": odd}), done("a", 11)], 11) == [[1, 1]], odd
            assert placed(["x", delegate(10, {"call_id": odd}), done("a", 11)], 11) == [[1, 1]], odd
            named = [delegate(10, {"id": odd, "call_id": "b"}), done("z", 6), "read", done("b", 11)]
            assert placed(["x", delegate(5, "z")] + named, 10) == [[3, 1]], odd

        # A sub-agent's session "p" continued by compaction: the continuation looks like a sub-agent it started.
        def rotated(configs, ended="compression", without=None):
            history({"p": ["x", delegate(10, "a"), done("a", 11)]}, [("p", 12)] * len(configs))
            db = sqlite3.connect(Path(d) / "state.db")
            db.executescript("alter table sessions add column end_reason;"
                             "alter table sessions add column model_config;")
            db.execute("update sessions set source='subagent', parent_session_id='g', end_reason=? where id='p'",
                       (ended,))
            db.executemany("update sessions set model_config=? where id=?",
                           [(config, f"child-id-{i}") for i, config in enumerate(configs)])
            if without:
                db.execute(f"alter table sessions drop column {without}")
            db.commit(); db.close()
            return bursts().get("subagent")

        real, inherited = '{"_delegate_from": "p"}', '{"_delegate_from": "g"}'
        assert rotated([real, inherited]) == [[1, 1]]
        unmarked = [None, "", "{}", '{"_delegate_from": null}', real[:-1], "[1]", '"p"', 7, b"\xff"]
        assert rotated([real] + unmarked) == [[1, 1]]
        assert rotated([real, inherited], without="model_config") is None
        for ended in (None, "agent_close"):
            assert rotated([real, inherited, None, real[:-1]], ended) == [[1, 4]], ended
        assert rotated([real, inherited, None], without="end_reason") == [[1, 3]]
    print("galaxy_graph: ok")
