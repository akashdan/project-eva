"""Eva core -- what kind of failure this was, so she (and the code) can react to it properly.

Before 2026-12-09 every failure reached the model as one string ("launch_app failed: ..."), so
it could not tell a timeout from a bug from "not found" from "the person said no", and retried or
gave up by guesswork. Every failed tool result now carries:

    error_kind  one of ErrorKind's values ("not_found", "timeout", ...)
    retryable   True only when running the SAME call again can reasonably succeed

classify() reads structured fields first (denied, elevation, timed_out, skipped, args_error),
which the pipeline sets itself; matching words in the error text is only the fallback.
Pure: no Qt, no Windows.
"""
import enum
import re

from core.effects import Effect


class ErrorKind(str, enum.Enum):
    ARGUMENT = "argument"              # the call itself was wrong (missing/unknown/malformed arguments)
    NOT_FOUND = "not_found"            # the window, file, element or app was not there
    DENIED = "denied"                  # the person said no
    ELEVATION = "elevation"            # an administrator window: a normal program cannot act on it
    SAFETY_REFUSED = "safety_refused"  # a policy (command denylist, finance guard, fair play) refused it
    TIMEOUT = "timeout"                # it did not finish in time (it may still finish later)
    TRANSIENT = "transient"            # busy, rate-limited, network blip: the same call may work soon
    UNAVAILABLE = "unavailable"        # a needed thing is missing (no browser, no key, not installed)
    UNVERIFIED = "unverified"          # it ran, but the result could not be confirmed
    STOPPED = "stopped"                # not run: the person stopped or interrupted
    TOOL_BUG = "tool_bug"              # the tool itself raised: Eva's fault, not the person's
    UNKNOWN = "unknown"


_WORDS = [
    (ErrorKind.NOT_FOUND, r"\b(not found|no such|could(?: not|n't) find|does(?: not|n't) exist|no (?:window|element|file|"
                          r"folder|match)|cannot find|can't find|unknown (?:window|element|app)|no longer exists)\b"),
    (ErrorKind.TIMEOUT, r"\b(timed? ?out|did not (?:finish|answer|respond)|took too long|deadline)\b"),
    (ErrorKind.TRANSIENT, r"\b(busy|try again|temporar(?:y|ily)|rate.?limit|overload|429|502|503|504|"
                          r"connection (?:reset|refused|aborted)|network)\b"),
    (ErrorKind.UNAVAILABLE, r"\b(not installed|not available|unavailable|not connected|no api key|"
                            r"is not running|missing)\b"),
    (ErrorKind.SAFETY_REFUSED, r"\b(refused|not allowed|blocked|forbidden|denylist)\b"),
    (ErrorKind.ARGUMENT, r"\b(missing (?:required )?argument|unexpected keyword|invalid (?:argument|value)|"
                         r"must be (?:a|an|one of)|malformed)\b"),
]

_SENTENCES = {
    ErrorKind.ARGUMENT: "The call was wrong: fix the arguments, do not repeat it unchanged.",
    ErrorKind.NOT_FOUND: "What it looked for is not there: look again (ui_tree, look_at_screen, list_folder) "
                         "before acting, rather than repeating the same call.",
    ErrorKind.DENIED: "The person said no. Do not repeat it or reach the same result another way.",
    ErrorKind.ELEVATION: "An administrator window: a normal program cannot act on it. Tell the person.",
    ErrorKind.SAFETY_REFUSED: "Refused by a safety rule. Do not look for a way around it; tell the person.",
    ErrorKind.TIMEOUT: "It did not finish in time and may still complete: check what actually happened "
                       "before repeating it.",
    ErrorKind.TRANSIENT: "A temporary problem: the same call may work in a moment.",
    ErrorKind.UNAVAILABLE: "Something it needs is missing: try a different way or tell the person what is needed.",
    ErrorKind.UNVERIFIED: "It ran, but the result could not be confirmed: look before reporting success.",
    ErrorKind.STOPPED: "Not run: the person stopped or interrupted.",
    ErrorKind.TOOL_BUG: "The tool itself failed (Eva's own fault). Try a different tool for the same goal.",
    ErrorKind.UNKNOWN: "",
}


def classify(result=None, exc: BaseException = None) -> ErrorKind:
    """The kind of a failed result (a tool's dict) or of an exception."""
    if exc is not None:
        name = type(exc).__name__.lower()
        if isinstance(exc, TimeoutError) or "timeout" in name:
            return ErrorKind.TIMEOUT
        if isinstance(exc, FileNotFoundError):
            return ErrorKind.NOT_FOUND
        if isinstance(exc, PermissionError):
            return ErrorKind.SAFETY_REFUSED
        if isinstance(exc, (ConnectionError,)) or "connection" in name or "ratelimit" in name:
            return ErrorKind.TRANSIENT
        return ErrorKind.TOOL_BUG
    if not isinstance(result, dict):
        return ErrorKind.UNKNOWN
    if result.get("error_kind"):
        try:
            return ErrorKind(result["error_kind"])
        except ValueError:
            pass
    if result.get("denied"):
        return ErrorKind.DENIED
    if result.get("elevated") or result.get("elevation"):
        return ErrorKind.ELEVATION
    if result.get("skipped"):
        return ErrorKind.STOPPED
    if result.get("timed_out"):
        return ErrorKind.TIMEOUT
    if result.get("args_error") or result.get("parameters") is not None and result.get("required") is not None:
        return ErrorKind.ARGUMENT
    if result.get("tool_bug"):
        return ErrorKind.TOOL_BUG
    text = " ".join(str(result.get(k) or "") for k in ("error", "note", "message")).lower()
    for kind, pattern in _WORDS:
        if re.search(pattern, text):
            return kind
    if result.get("verified") is False:
        return ErrorKind.UNVERIFIED
    return ErrorKind.UNKNOWN


def retryable(kind: ErrorKind, effect: Effect) -> bool:
    """May the SAME call simply be run again, automatically? Only a temporary problem on a call that
    changes nothing. A timeout is never retried: deadline.py abandons a hung call rather than killing it,
    so a retry would stack a second hung call behind the first, and an action that timed out may still
    complete on its own."""
    return kind == ErrorKind.TRANSIENT and effect == Effect.OBSERVE


def sentence(kind: ErrorKind) -> str:
    return _SENTENCES.get(kind, "")


def annotate(result: dict, effect: Effect) -> dict:
    """Adds error_kind and retryable to a failed result (only added keys; nothing else changes)."""
    if not isinstance(result, dict) or result.get("ok") is not False:
        return result
    kind = classify(result)
    out = {**result, "error_kind": kind.value, "retryable": retryable(kind, effect)}
    if kind == ErrorKind.TIMEOUT and effect not in (Effect.OBSERVE,):
        out["may_still_complete"] = True
    return out
