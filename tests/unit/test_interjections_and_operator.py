"""What the person says mid-task is read whole-word; the operator does not burn its steps on noise."""
import pytest

from core import interject
from core import operator as op


@pytest.mark.parametrize("text,kind", [
    ("stop", "stop"),
    ("Eva, cancel that", "stop"),
    ("stop, open Notepad instead", "stop"),
    ("never mind - just open the calculator", "stop"),
    ("start the stopwatch too", ""),
    ("use the bus stop near home", ""),
    ("I cannot find it on my side", ""),
    ("cancel my meeting tomorrow", ""),          # a task, not a stop
    ("don't close the other tab", "negative"),
    ("not that one, the second", "negative"),
    ("that's the wrong file", "negative"),
    ("also make it bold", ""),
])
def test_interjection_kinds(text, kind):
    assert interject.kind(text) == kind


def test_a_harmless_addition_adds_no_cancellation_note(scripted):
    eva, _, calls = scripted(("", [("get_current_time", {})]), ("Done.", []),
                             tools={"get_current_time": lambda: {"ok": True}})
    pending = [("and start the stopwatch", "voice")]
    eva.handle("time?", "chat", interjections=lambda: [pending.pop()] if pending else [])
    sent = "\n".join(str(m["content"]) for m in calls[0]["messages"])
    assert "stopwatch" in sent and "CANCELLATION" not in sent and "NEGATIVE CONSTRAINT" not in sent


def _operator(replies, dispatch_result=None):
    calls = []

    def observe(*a):
        return {"b64": "x", "dims": (1000, 600), "marks": [], "title": "App", "window": 7, "fp": "s",
                "scale": 1.0, "origin": (0, 0)}

    def dispatch(tool, args):
        calls.append((tool, dict(args)))
        return dict((dispatch_result or {}).get(tool) or {"ok": True})
    queue = list(replies)
    o = op.Operator(dispatch, observe, lambda p, obs: queue.pop(0) if queue else '{"action": "stuck", "say": "x"}',
                    sleep=lambda s: None)
    return o, calls


def test_unreadable_replies_end_the_job_after_three():
    o, _ = _operator(["garbage"] * 10)
    out = o.run("do a thing")
    assert out["ok"] is False and "could not be read 3 times" in out["error"] and "plan" not in out


def test_a_readable_reply_resets_the_count():
    o, _ = _operator(["garbage", "garbage", '{"action": "wait", "seconds": 0}', "garbage", "garbage",
                      '{"action": "done", "say": "finished"}'])
    assert o.run("do a thing")["ok"]


def test_a_failed_enter_after_typing_is_not_reported_as_typed():
    o, calls = _operator([], dispatch_result={"send_hotkey": {"ok": False, "error": "refused"}})
    said, r = o._act({"action": "type", "text": "hello", "enter": True}, {"window": 7, "marks": [], "dims": (1000, 600)})
    assert [c[0] for c in calls] == ["type_text", "send_hotkey"]
    assert r["ok"] is False and "Enter failed" in r["error"]
