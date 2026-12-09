"""Eva core -- what to do after a failed step, decided by code from the failure's kind (core/errors.py).

  * Retry: only a TRANSIENT failure of a step that changes nothing (OBSERVE), once, after a short wait
    that "stop" ends at once. Tools that already retry inside (the vision model's own retries and pacing)
    are not retried again on top.
  * Anything that acts (INTERACT and above) is NEVER retried automatically -- a click or a move that
    seemed to fail may have happened -- and a TIMEOUT is never retried (deadline.py abandons a hung call
    rather than killing it, so a retry would stack a second hung call behind the first).
  * Otherwise the result gets recovery hints: other tools that reach the same goal, so the model tries a
    different route instead of the same call again.
Every retry goes through the agent's dispatch, so the permission gate sees it like any other call.
Pure: no Qt, no Windows.
"""
from core.effects import Effect
from core.errors import ErrorKind

RETRY_WAIT_SECONDS = 1.0

# These already retry, pace or fall back inside: another retry on top only doubles the wait.
RETRIES_INSIDE = {"look_at_screen", "locate_on_screen", "operate_computer", "browser_act", "read_web_page",
                  "web_search", "screenshot", "youtube_transcript", "read_feed", "wait_for_person"}

# (tool, kind) -> other routes to the same goal. kind None = any failure of that tool.
_ROUTES = {
    ("locate_on_screen", ErrorKind.NOT_FOUND): ["ui_tree", "read_screen_elements", "look_at_screen"],
    ("click_element", ErrorKind.NOT_FOUND): ["read_screen_elements", "locate_on_screen"],
    ("type_into_element", ErrorKind.NOT_FOUND): ["read_screen_elements", "click_coords then type_text"],
    ("focus_window", ErrorKind.NOT_FOUND): ["list_windows", "launch_app"],
    ("launch_app", ErrorKind.NOT_FOUND): ["find_files", "find_skill"],
    ("read_file", ErrorKind.NOT_FOUND): ["find_files", "list_folder"],
    ("move_file", ErrorKind.NOT_FOUND): ["find_files", "list_folder"],
    ("browser_act", None): ["operate_computer", "page_elements then page_click"],
    ("click_coords", None): ["locate_on_screen", "click_element"],
    ("read_web_page", None): ["browser_open", "web_search"],
}


def should_retry(name: str, effect: Effect, kind: ErrorKind, attempts: int) -> bool:
    return (attempts == 0 and kind == ErrorKind.TRANSIENT and effect == Effect.OBSERVE
            and name not in RETRIES_INSIDE)


def hints(name: str, kind: ErrorKind):
    return _ROUTES.get((name, kind)) or _ROUTES.get((name, None)) or []


def after_failure(name, args, effect, result, rerun, wait):
    """result: an annotated failed result. rerun() runs the same call again through the pipeline;
    wait(seconds) sleeps and may raise to abandon (a stop). Returns the result to give the model."""
    if not isinstance(result, dict) or result.get("ok") is not False:
        return result
    try:
        kind = ErrorKind(result.get("error_kind") or "unknown")
    except ValueError:
        kind = ErrorKind.UNKNOWN
    if kind in (ErrorKind.DENIED, ErrorKind.STOPPED, ErrorKind.SAFETY_REFUSED, ErrorKind.ELEVATION):
        return result                        # never routed around
    if should_retry(name, effect, kind, 0):
        try:
            wait(RETRY_WAIT_SECONDS)
        except Exception:
            return result                    # stopped while waiting: the first answer stands
        again = rerun()
        if isinstance(again, dict):
            return {**again, "retried": 1}
        return result
    routes = hints(name, kind)
    if routes:
        return {**result, "recovery": {"try_instead": routes,
                                       "why": "the same call again is unlikely to work"}}
    return result
