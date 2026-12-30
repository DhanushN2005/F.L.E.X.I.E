"""Going on with a task that stopped, and the tasks that wait for a time, a file or a phrase (core/tasks/)."""
from __future__ import annotations

import re

from core.feature_registry import on_startup, register

_APPROVED = re.compile(r"^continue task (?P<id>\d+) ok (?P<token>[0-9a-f]{8})$", re.I)
_GO_ON = re.compile(r"^\s*(?:please\s+)?(?:continue|resume|finish|go\s+on\s+with)\s+(?:the|my|that|this|last)\s+(?:last\s+)?task\s*[.!]*$", re.I)
_RUN = re.compile(r"^run saved task (?P<id>\d+)$", re.I)
_LIST = re.compile(r"^\s*(?:please\s+)?(?:list|show|what\s+are)\s+(?:me\s+)?(?:all\s+)?(?:my\s+|the\s+)?(?:triggers|waiting\s+tasks)\s*[.?]*$", re.I)
_CANCEL = re.compile(r"^\s*(?:please\s+)?(?:cancel|delete|remove|stop)\s+(?:(?P<all>all)\s+(?:my\s+|the\s+)?triggers|(?:the\s+|my\s+)?trigger\s+"
                     r"(?:number\s+)?(?P<id>\d+))\s*[.!]*$", re.I)

_KEEP = re.compile(r"^\s*(?:please\s+)?(?:save|remember|record|keep)\s+(?:that|this|the|my)\s+(?:last\s+)?(?:task|job)\s+as\s+(?:a\s+|my\s+)?"
                   r"(?:routine\s+)?(?:called\s+|named\s+)?(?P<name>.{2,60}?)\s*[.!]*$", re.I)


def go_on(orch, command: str) -> bool:
    from core import tasks
    m = _APPROVED.match(command.strip())
    done = tasks.resume(orch, int(m["id"]), m["token"]) if m else tasks.resume(orch)
    if done is None:
        if m:
            orch.speak("That task is already finished or cancelled.")
            return True
        from core.jobs.handler import handle_job_intent  # "resume the task" may mean the build project
        return handle_job_intent(orch, "job_resume", command) is not False
    return True


def run_saved(orch, command: str) -> bool:
    from core.tasks import triggers
    return triggers.run_saved(orch, int(_RUN.match(command.strip())["id"]))


def show(orch, command: str) -> bool:
    from core.tasks import triggers
    orch.speak(triggers.listing())
    return True


def cancel(orch, command: str) -> bool:
    from core.tasks import triggers
    m = _CANCEL.match(command)
    if not m:
        orch.speak("Which one? Say 'list my triggers' to see their numbers.")
        return True
    n = triggers.cancel(None if m["all"] else int(m["id"]))
    orch.speak(f"Cancelled {n} trigger{'s' if n != 1 else ''}." if n else "There is no such trigger.")
    return True


def keep(orch, command: str) -> bool:
    from core.tasks import triggers
    orch.speak(triggers.keep(orch, _KEEP.match(command)["name"].strip(" .!\"'")))
    return True


def _start(orch) -> None:
    from core.tasks import triggers
    if triggers.load():
        triggers.begin(orch)


register("task_continue", go_on, patterns=[(_APPROVED, 1.0), (_GO_ON, 0.99)], effect="write", example="continue the task",
         summary="go on with a task of several steps that was stopped, interrupted or partly failed")
register("task_saved_run", run_saved, patterns=[(_RUN, 1.0)], effect="write", example="run saved task 1", summary="run a waiting task now")
register("task_triggers", show, patterns=[(_LIST, 0.99)], effect="read", example="list my triggers",
         summary="show the tasks that wait for a time, a file, the battery or a phrase")
register("task_trigger_cancel", cancel, patterns=[(_CANCEL, 0.99)], effect="write", example="cancel trigger 1",
         summary="cancel a waiting task")
register("task_keep", keep, patterns=[(_KEEP, 0.99)], effect="write", example="save that task as morning report",
         summary="save the task just finished under a name, to run the same steps again by saying it")
on_startup("task triggers", _start)
