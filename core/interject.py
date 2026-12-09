"""Eva core -- what something said WHILE she works means for the running task.

Before 2026-12-09 this was substring matching: "stop" matched "stopwatch" and "bus stop", and "not "
matched "I cannot find it", so harmless additions injected TASK CANCELLATION or CRITICAL NEGATIVE
CONSTRAINT notes while the task carried on. Now:
  * a stop is the runtime's own stop test (STOP_PHRASE / is_stop_phrase), on the whole phrase or on
    its leading clause -- "stop, open Notepad instead" cancels the old task and asks for a new one;
  * a negative constraint needs a real negation word, whole-word.
Pure: no Qt.
"""
import re

NEGATIVE = re.compile(r"\b(don'?t|do not|never|stop doing|avoid|not (?:that|this|there|on|in|the)|wrong)\b",
                      re.IGNORECASE)
_CLAUSE = re.compile(r"[,;:.!?]|\s[-–—]+\s|\b(?:and|then|instead)\b", re.IGNORECASE)


def is_stop(text: str) -> bool:
    from core import runtime
    text = (text or "").strip()
    if not text:
        return False
    if runtime.is_stop_phrase(text):
        return True
    lead = _CLAUSE.split(text, maxsplit=1)[0].strip()
    return bool(lead) and lead != text and bool(runtime.STOP_PHRASE.match(lead))


def is_negative(text: str) -> bool:
    return bool(NEGATIVE.search(text or ""))


def kind(text: str) -> str:
    """"stop", "negative" or ""."""
    if is_stop(text):
        return "stop"
    if is_negative(text):
        return "negative"
    return ""
