"""One model call turns a request, in any words or language, into linked steps; this module checks them before anything runs.

    {"steps": [{"id": "s1", "do": "web_answer", "args": {"question": "..."}},
               {"id": "s2", "do": "save_file", "args": {"name": "a.txt", "folder": "downloads", "content": "$s1"}}]}

``$s1`` is what step s1 produced; ``$s1.path`` / ``.name`` / ``.count`` / ``.items`` are its facts; ``$item`` is the current one in a
``for_each``. A plan that names an unknown tool, a later step, or a file the user never named is refused with the reason, and the
model gets one chance to repair it.
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field

from core.tasks.tools import TOOLS, S

MAX_STEPS = 16
REF = re.compile(r"\$(s\d{1,2}|item)(?:\.([a-z_]+))?")
FACTS = frozenset({"path", "name", "stem", "folder", "count", "words", "lines", "size_mb", "age_days", "items", "title", "n"})
FILE_TOOLS = frozenset({"screenshot", "save_file", "read_file", "move_file", "copy_file", "rename_file", "create_folder", "open_file", "unzip",
                        "zip_files"})
OPS = ("contains", "not contains", ">=", "<=", "!=", "=", ">", "<", "exists", "missing")


@dataclass
class Step:
    id: str
    do: str
    args: dict = field(default_factory=dict)
    after: list = field(default_factory=list)
    for_each: str = ""
    when: dict = field(default_factory=dict)            # {"value": "$s1.count", "op": ">", "than": "0"}
    ask_first: bool = False

    def refs(self) -> set[str]:
        blob = json.dumps([self.args, self.for_each, self.when], ensure_ascii=False)
        found = {m[1] for m in REF.finditer(blob) if m[1] != "item"}
        if "notepad" in self.args:
            found.add(str(self.args["notepad"]).lstrip("$"))
        return found | set(self.after)


@dataclass
class Plan:
    goal: str
    steps: list[Step] = field(default_factory=list)
    kind: str = "task"                                   # task | single | ask
    question: str = ""
    cannot: str = ""
    start: dict = field(default_factory=dict)            # a trigger: when to run it (core/tasks/triggers.py)

    def dump(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False)

    @staticmethod
    def load(text: str) -> Plan:
        d = json.loads(text)
        d["steps"] = [Step(**s) for s in d["steps"]]
        return Plan(**d)


def _tool_lines(names) -> str:
    return "\n".join(f"- {t.name}({', '.join(t.params)}): {t.about}" for t in TOOLS.values() if t.name in names)


SYSTEM = f"""You plan tasks for Flexie, a Windows assistant. The user may write in any language, slang or with typos: plan the MEANING. Reply with one JSON object only:
{{"steps":[{{"id":"s1","do":"tool","args":{{}}}}]}} | {{"single":true}} | {{"ask":"one short question"}}
Tools (* = required):
{_tool_lines(set(TOOLS) - {"on_screen"})}
Linking: "$s1" in an arg = the text step s1 produced; $s1.path .name .count .items = its facts ($s1.words .lines = how many, for a file that was read). Join several: "$s1\\n\\n$s2".
Optional step fields: "for_each":"$s1.items" (args then use $item.path, $item.name, $item.stem, $item.n = 1, 2, 3..., e.g. {{"id":"s2","do":"rename_file","for_each":"$s1.items","args":{{"file":"$item.path","new_name":"trip $item.n"}}}}); an "if" there may test $item too, e.g. "all except a.txt" = $item.name != a.txt; "if":{{"value":"$s1.count","op":">","than":"0"}} with op one of {', '.join(OPS)}; "after":["s2"]; "ask_first":true when the user wants to see or approve before it happens.
Optional top field "start" when it must run later or repeatedly: {{"in_minutes":10}} | {{"at":"18:00","every":"once|day|weekday|monday"}} | {{"file_in":"downloads","pattern":"*.zip"}} | {{"file_changed":"notes.txt"}} | {{"battery_below":20}} | {{"phrase":"standup"}}. With file_in / file_changed the file is $item.path.
Rules:
1. Every part of the request becomes a step, in the user's order; add nothing they did not ask for. A part no tool can do: put it in "cannot":"...", never drop it silently.
2. Two questions = two web_answer steps. Facts, people and news come from web_answer, never from you.
3. A report or page: make_report, then save_file with content "$sN", then open_file with file "$sM.path".
4. "Those", "it", "both", "that notepad" point to earlier steps: link them.
   Give "folder" only when the user said one. Never ask where a file is: the tools look for it.
5. Copy file names, folders, browsers and addresses exactly as written. Never invent an address or a file name; if one is needed and missing, ask.
6. Exact text the user dictated goes in as is; do not use write_text for it.
7. {{"single":true}} only for one plain command, a question, or conversation."""

ON_SCREEN = "\nInteractive mode is on. One more tool:\n" + _tool_lines({"on_screen"}) + "\nUse it for clicking, typing and reading in open apps."

EXAMPLE = """Example. Request: look up what a black hole is and the height of everest, put both in notepad, make an html page from them in downloads called facts.html, close the notepad and show the page in firefox
{"steps":[{"id":"s1","do":"notepad_open","args":{}},{"id":"s2","do":"web_answer","args":{"question":"What is a black hole?"}},{"id":"s3","do":"web_answer","args":{"question":"How high is Mount Everest?"}},{"id":"s4","do":"notepad_write","args":{"notepad":"s1","text":"$s2\\n\\n$s3"}},{"id":"s5","do":"make_report","args":{"title":"Black holes and Mount Everest","instructions":"a well formatted page","sources":"$s2\\n\\n$s3"}},{"id":"s6","do":"save_file","args":{"name":"facts.html","folder":"downloads","content":"$s5"}},{"id":"s7","do":"notepad_close","args":{"notepad":"s1"}},{"id":"s8","do":"open_file","args":{"file":"$s6.path","browser":"firefox"}}]}"""


def _first_json(text: str) -> dict | None:
    dec = json.JSONDecoder()
    for m in re.finditer(r"\{", text or ""):
        try:
            obj, _end = dec.raw_decode(text[m.start():])
        except ValueError:
            continue
        if isinstance(obj, dict) and ({"steps", "single", "ask"} & set(obj)):
            return obj
    return None


def _named_files(goal: str) -> list[str]:
    from utils.file_names import KNOWN_EXTS
    return re.findall(rf"[\w()\-]+(?:\.[\w()\-]+)*\.(?:{'|'.join(KNOWN_EXTS)})\b", goal, re.I)


def _stranger(question: str, goal: str) -> str:
    """A name or file in the question that the request never mentioned: the model mixed it up with the conversation or an example."""
    words = re.findall(r"(?<![.?!]\s)(?<!^)\b[A-Z][a-z]{2,}\b", question.strip()) + _named_files(question)
    known = goal.lower() + " word excel notepad chrome edge firefox windows downloads documents desktop pictures music videos flexie"
    return next((w for w in words if w.lower() not in known), "")


def _where_files_are(orch, goal: str) -> str:
    """"notes.txt is in Desktop": looked up here, so the model neither guesses nor asks. Folder names only, no full paths."""
    import os
    said = []
    for name in dict.fromkeys(_named_files(goal)):
        try:
            path, _many = orch.files.resolve_item(name)
        except Exception:  # noqa: BLE001
            continue
        said.append(f"{name} is in {os.path.basename(os.path.dirname(path))}" if path else f"{name} does not exist yet")
    return "Files: " + "; ".join(said) + ".\n" if said else ""


def parse(goal: str, raw: str, known: str = "") -> tuple[Plan | None, str]:
    """(plan, "") or (None, what is wrong). ``known``: recent conversation, where an address may also come from."""
    d = _first_json(re.sub(r"\$(s\d{1,2})(?:\.items)?\[0\]", r"$\1", raw or ""))          # "the first one": $s1.path is that already
    if d is None:
        when = re.search(r'\{\s*"start"\s*:\s*(\{[^{}]*\})\s*\}', raw or "")          # only a trigger: "tell me when notes.txt changes"
        try:
            start = json.loads(when[1]) if when else {}
        except ValueError:
            start = {}
        if not (start.get("file_in") or start.get("file_changed")):
            return None, "no JSON object with steps" + (": \"start\" also needs \"steps\", what to do then" if when else "")
        d = {"start": start, "steps": [{"id": "s1", "do": "tell", "args": {
            "text": "$item.name has changed." if start.get("file_changed") else "$item.name has arrived."}}]}
    if isinstance(d.get("ask"), str) and d["ask"].strip():
        if d["ask"].strip().lower().rstrip("?.") == "one short question":
            return None, "\"one short question\" is only the format; the request is clear enough, so plan it"
        if re.match(r"(?:do you want|would you like|should i|shall i)\b", d["ask"].strip(), re.I) and not re.search(r"\bor\b", d["ask"]):
            return None, "the user already asked for this, so do not ask again; plan it (\"ask_first\":true if they want to see it first)"
        odd = _stranger(d["ask"], goal)
        if odd:
            return None, f"the question is about {odd!r}, which is not in the request; plan the request itself"
        return Plan(goal, kind="ask", question=d["ask"].strip()[:300]), ""
    if d.get("single") is True:
        return Plan(goal, kind="single"), ""
    rows = d.get("steps")
    if not isinstance(rows, list) or not rows:
        return None, "steps must be a non-empty list"
    if len(rows) > MAX_STEPS:
        return None, f"at most {MAX_STEPS} steps; use for_each for repeated work"
    from core import leftover
    rows = _in_order(rows)
    steps: list[Step] = []
    seen: dict[str, Step] = {}
    first = d.get("start") if isinstance(d.get("start"), dict) else {}
    arriving = bool(first.get("file_in") or first.get("file_changed"))            # $item is then the file that arrived
    for n, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            return None, f"step {n} is not an object"
        inner = row.get("args") if isinstance(row.get("args"), dict) else {}
        if str(row.get("do") or "").lower() == "for_each" and inner.get("do") in TOOLS and isinstance(inner.get("args"), dict):
            row = {**row, "for_each": str(inner.get("for_each") or inner.get("items") or row.get("for_each") or ""), "do": inner["do"],
                   "args": inner["args"], "if": inner.get("if") or row.get("if")}      # the step written inside a "for_each" step
        sid, do = str(row.get("id") or f"s{n}"), str(row.get("do") or "")
        tool = TOOLS.get(do)
        if tool is None:
            field = {"for_each": '"for_each":"$s1.items"', "if": '"if":{...}'}.get(do.lower())
            return None, f"{sid}: there is no tool {do!r}" + (
                f"; it is a field of an ordinary step: {{\"id\":\"{sid}\",\"do\":\"<a tool>\",{field},\"args\":{{...}}}}" if field else "")
        if sid in seen or not re.fullmatch(r"s\d{1,2}", sid):
            return None, f"{sid}: ids must be s1, s2, ... and different"
        args = dict(row["args"]) if isinstance(row.get("args"), dict) else {}
        for k in ("if", "for_each", "after", "ask_first"):            # a step field written among the arguments
            if k in args and k not in tool.params and k + "*" not in tool.params:
                row = {k: args.pop(k), **{a: b for a, b in row.items() if a != k or b}}
        for p in tool.params:                                          # an argument written beside "args"
            k = p.rstrip("*")
            if k not in args and isinstance(row.get(k), str) and row[k].strip():
                args[k] = row[k]
        names = {p.rstrip("*"): p.endswith("*") for p in tool.params}
        clean = {}
        for k, v in args.items():
            if k not in names:
                return None, f"{sid}: {do} has no argument {k!r}; it takes {', '.join(tool.params) or 'none'}"
            if v is None or v == "":
                continue
            clean[k] = "\n\n".join(str(x) for x in v) if isinstance(v, list) else str(v)
        for k, need in names.items():
            if need and not clean.get(k, "").strip():
                return None, f"{sid}: {do} needs {k!r}" + (', the whole command in words: "args":{"command":"volume 10"}' if do == "command" else "")
        cond = row.get("if") or {}
        if isinstance(cond, dict) and isinstance(cond.get("op"), str):
            op = " ".join(cond["op"].lower().replace("_", " ").split())
            cond = {**cond, "op": _SAME_OP.get(op, op)}
        if cond and (not isinstance(cond, dict) or cond.get("op") not in OPS or "value" not in cond):
            return None, f"{sid}: if needs value, op ({', '.join(OPS)}) and than"
        after = [str(x) for x in (row.get("after") or [])] if isinstance(row.get("after"), list) else []
        st = Step(sid, do, clean, after, str(row.get("for_each") or ""), {k: str(v) for k, v in cond.items()}, row.get("ask_first") is True)
        if not arriving:
            _each(st, seen)
        many = re.match(r"\$(s\d{1,2})(?:\.path)?$", st.args.get("file", "").strip()) if not st.for_each else None
        if many and "[0]" not in (raw or "") and many[1] in seen and seen[many[1]].do == "list_files" and not {"limit", "order"} & set(seen[many[1]].args):
            return None, (f"{sid}: {many[1]} is a list, and this would use only its first file. For every file add "
                          f"\"for_each\":\"${many[1]}.items\" and use $item.path; for one file give {many[1]} \"limit\":\"1\"")
        if st.for_each and do == "rename_file" and "$item" not in clean["new_name"]:
            return None, f"{sid}: every file would get the same name; use one step with a different name for each, like \"trip $item.n\""
        err = _check_refs(st, tool, seen, bool(isinstance(d.get("start"), dict) and
                                               (d["start"].get("file_in") or d["start"].get("file_changed"))))
        if err:
            return None, f"{sid}: {err}"
        if do == "command":
            left = leftover.find(clean["command"], "app_op")
            if re.match(r"(?:if|unless|when)\b", clean["command"].strip(), re.I) or (left is not None and left.kind == "condition"):
                return None, f"{sid}: a command is one plain action; put the condition in the \"if\" field of the step, and add no action the user did not ask for"
        if do == "make_value" and re.search(r"uuid|guid", clean["what"], re.I) and not re.search(r"uuid|guid|\bids?\b", goal, re.I):
            return None, f"{sid}: nobody asked for a uuid; leave that step out"
        if do == "make_value" and not re.search(r"uuid|guid|pass", clean["what"], re.I):
            return None, f"{sid}: make_value only makes a password or a uuid; counts are facts of a file that was read: $s1.words, $s1.lines"
        if do == "mail_draft" and clean["to"].lower() not in f"{goal}\n{known}".lower():
            return None, f"{sid}: the address {clean['to']!r} was not given by the user; ask for it"
        steps.append(st)
        seen[sid] = st
    flat = json.dumps([[s.args, s.when] for s in steps if s.do != "tell"], ensure_ascii=False)      # talking about a file is not using it
    err = _spared(goal, steps) or _left_over(goal, known, steps)
    if err:
        return None, err
    start = d.get("start") if isinstance(d.get("start"), dict) else {}
    cannot = str(d.get("cannot") or "").strip()[:300]
    for name in _named_files(goal):
        if name.lower() not in (flat + json.dumps(start) + cannot).lower():
            return None, f"the user named the file {name!r}, but no step uses it"
        for s in steps:                                             # the user's own capitals
            for k in ("name", "new_name", "file"):
                if s.args.get(k, "").lower() == name.lower():
                    s.args[k] = name
    if start:
        from core.tasks import triggers
        err = triggers.check(start)
        if err:
            return None, "start: " + err
    return Plan(goal, steps, cannot=cannot, start=start), ""


def _in_order(rows: list) -> list:
    """Steps written before the step they use are moved behind it; a circle is left as it is, for the check to refuse."""
    left, out, done = list(rows), [], set()
    ids = {str(r.get("id")) for r in rows if isinstance(r, dict)}
    while left:
        for r in left:
            uses = {m for m in re.findall(r"\$(s\d{1,2})", json.dumps(r))} if isinstance(r, dict) else set()
            if not (uses & ids) - done:
                break
        else:
            return rows
        left.remove(r)
        out.append(r)
        done.add(str(r.get("id")) if isinstance(r, dict) else "")
    return out


_MAKES = {"save_file": "name", "screenshot": "name", "create_folder": "name", "zip_files": "name", "rename_file": "new_name"}


def _spared(goal: str, steps: list[Step]) -> str:
    """"Delete all ... except todo.txt": a file the user named must not go down with a whole list unnoticed, in any wording or language."""
    for i, st in enumerate(steps):
        if st.do != "delete_file" or not st.for_each:
            continue
        source = next((s for s in steps if s.id == st.for_each.lstrip("$").split(".")[0]), st)
        ok = json.dumps([st.when, source.args, [s.args for s in steps[:i] if s.do != "tell"],
                         [s.args.get(_MAKES[s.do], "") for s in steps if s.do in _MAKES and s.args.get("file", "") != s.args.get(_MAKES[s.do], "")
                          and not s.args.get("file", "").lower().endswith(s.args.get(_MAKES[s.do], "").lower() or "?")]], ensure_ascii=False).lower()
        for name in _named_files(goal):
            if name.lower() not in ok:
                return (f"{st.id} would delete {name!r} too. If it must stay, add to {st.id}: "
                        f"\"if\":{{\"value\":\"$item.name\",\"op\":\"!=\",\"than\":\"{name}\"}}")
    return ""


def _left_over(goal: str, known: str, steps: list[Step]) -> str:
    """A file to be made that only the earlier conversation named, while this request names its own files."""
    mine = [n.lower() for n in _named_files(goal)]
    old = [n.lower() for n in _named_files(known or "")]
    for s in steps:
        name = s.args.get("name", "").lower()
        if s.do in ("save_file", "screenshot") and mine and name in old and name not in mine:
            return f"{s.id}: {name!r} belongs to an earlier request; plan only the new one"
    return ""


_SAME_OP = {"==": "=", "equals": "=", "equal": "=", "is": "=", "eq": "=", "<>": "!=", "!==": "!=", "ne": "!=", "is not": "!=", "not equal": "!=",
            "not equals": "!=", "not equal to": "!=", "not": "!=", "greater than": ">", "gt": ">", "less than": "<", "lt": "<", "gte": ">=",
            "lte": "<=", "does not contain": "not contains", "not exists": "missing", "does not exist": "missing"}


def _each(st: Step, seen: dict[str, Step]) -> None:
    """A whole list given where one file belongs ("file":"$s1.items"), or "$item" without saying of which list when there is only
    one: both can only mean "do this for each of them"."""
    if st.for_each or st.do == "zip_files":
        return
    for key in ("file", "path"):
        m = re.fullmatch(r"\$(s\d{1,2})\.items(\.path)?", st.args.get(key, "").strip())
        if m and m[1] in seen and seen[m[1]].do == "list_files":
            st.for_each, st.args[key] = f"${m[1]}.items", "$item.path"
            return
    lists = [sid for sid, s in seen.items() if s.do == "list_files"]
    if len(lists) == 1 and any("$item" in v for v in [*st.args.values(), *st.when.values()]):
        st.for_each = f"${lists[0]}.items"


def _check_refs(st: Step, tool, seen: dict[str, Step], arriving: bool = False) -> str:
    if st.for_each:
        m = re.fullmatch(r"\$?(s\d{1,2})(?:\.items)?", st.for_each)
        if not m or m[1] not in seen:
            return "for_each must be the items of an earlier step, like $s1.items"
        if seen[m[1]].do != "list_files" and not seen[m[1]].for_each:
            return f"{m[1]} does not produce a list of files"
        st.for_each = f"${m[1]}.items"
    for k in ("notepad",):
        if k in st.args:
            sid = st.args[k].lstrip("$").split(".")[0]
            if sid not in seen or seen[sid].do != "notepad_open":
                return "notepad must be the id of the notepad_open step"
            st.args[k] = sid
    for sid in st.after:
        if sid not in seen:
            return f"after names {sid}, which is not an earlier step"
    for key, value in [*st.args.items(), *(("if", v) for v in st.when.values())]:
        kind = tool.params.get(key, tool.params.get(key + "*", "text"))
        for m in REF.finditer(value):
            sid, fact = m[1], m[2] or ""
            if sid == "item":
                if not st.for_each and not arriving:
                    return "$item only works together with for_each"
            elif sid not in seen:
                return f"${sid} is not an earlier step"
            if kind == S and not fact:
                if sid == "item" or seen[sid].do in FILE_TOOLS:
                    st.args[key] = re.sub(rf"\${sid}(?![\w.])", f"${sid}.path", st.args[key])
                else:
                    return f"{key} cannot be the text of ${sid}: only the user's words or $sN.path / .name may go there"
            elif kind == S and fact not in FACTS:
                return f"${sid}.{fact} is not a fact; use one of {', '.join(sorted(FACTS))}"
    return ""


def make(orch, goal: str, context: str = "", ask=None) -> tuple[Plan | None, str]:
    """Ask the model for a plan. (None, reason) when there is no usable one."""
    import datetime as dt

    from core.tasks.tools import ask_model
    ask = ask or ask_model
    system = SYSTEM
    try:
        from core.ui import mode as ui_mode
        system += ON_SCREEN if ui_mode.active(orch) else ""
    except Exception:  # noqa: BLE001
        pass
    head = f"{EXAMPLE}\n\nNow: {dt.datetime.now():%A %Y-%m-%d %H:%M}\n" + (
        f"Earlier conversation (only to understand words like \"it\"; plan only the new request):\n{context[-900:]}\n" if context else "") + \
        _where_files_are(orch, goal)
    prompt, why = f"{head}Request: {goal}", ""
    for _attempt in range(2):
        raw = ask(orch, prompt, system, 1100)
        if not raw:
            return None, "no model"
        plan, why = parse(goal, raw, context)
        if plan is not None:
            return plan, ""
        prompt = f"{head}Request: {goal}\n\nYour last plan was refused: {why}. Send the whole corrected JSON."
    return None, why
