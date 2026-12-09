"""Eva core -- what happened, as events for her inner state (the avatar page's appraise()).

The body reacts in the page, at frame rate, from its own inner state (web/avatar_3d.html,
"a living body"); Python only says WHAT HAPPENED, never how to move. This module turns the agent's
events into those small JSON events. Pure: no Qt.

    tool_started(name, args)          -> {"kind": "tool_start", "effect", "x", "y"} or None
    tool_finished(name, args, result) -> {"kind": "tool_result", "ok", "verified", "severity"} or None
    task_ended(card)                  -> {"kind": "task_end", "status", "size"} or None
    thinking() / heard() / praised()
"""
from core.errors import ErrorKind

# How much a failure of each kind should shake her (0 = not at all). A "no" from the person is not her
# failure; a bug in her own tool is the worst; a timeout or a missing thing is in between.
SEVERITY = {
    ErrorKind.DENIED: 0.15, ErrorKind.STOPPED: 0.0, ErrorKind.TRANSIENT: 0.3, ErrorKind.ARGUMENT: 0.35,
    ErrorKind.NOT_FOUND: 0.5, ErrorKind.UNVERIFIED: 0.4, ErrorKind.UNAVAILABLE: 0.55,
    ErrorKind.SAFETY_REFUSED: 0.4, ErrorKind.ELEVATION: 0.45, ErrorKind.TIMEOUT: 0.6,
    ErrorKind.TOOL_BUG: 0.75, ErrorKind.UNKNOWN: 0.5,
}
# Her own bookkeeping and body tools: not events of the task.
QUIET = {"update_plan", "use_tools", "play_animation", "stop_animation", "walk_to_screen", "go_home",
         "sit_on_window", "sit_down", "stand_up", "recall", "remember", "get_current_time"}


def tool_started(name, args, effect=None):
    if name in QUIET:
        return None
    ev = {"kind": "tool_start", "effect": getattr(effect, "name", str(effect or ""))}
    args = args if isinstance(args, dict) else {}
    for kx, ky in (("x", "y"), ("from_x", "from_y")):
        try:
            if kx in args and ky in args:
                ev["x"], ev["y"] = int(args[kx]), int(args[ky])
                break
        except (TypeError, ValueError):
            pass
    return ev


def tool_finished(name, args, result):
    if name in QUIET or not isinstance(result, dict) or result.get("skipped"):
        return None
    if result.get("ok") is not False:
        return {"kind": "tool_result", "ok": True, "verified": result.get("verified") is True}
    try:
        kind = ErrorKind(result.get("error_kind") or "unknown")
    except ValueError:
        kind = ErrorKind.UNKNOWN
    severity = SEVERITY.get(kind, 0.5)
    if severity <= 0:
        return None
    return {"kind": "tool_result", "ok": False, "severity": round(severity, 2)}


def task_ended(card):
    card = card or {}
    status = card.get("status")
    if status not in ("done", "failed", "not_confirmed"):
        return None
    return {"kind": "task_end", "status": status, "size": len(card.get("steps") or [])}


def thinking():
    return {"kind": "thinking"}


def heard():
    return {"kind": "heard"}


def praised():
    return {"kind": "praise"}
