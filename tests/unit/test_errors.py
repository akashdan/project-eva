"""Failures carry their kind; turns end honestly; a crash keeps the record of what really ran."""
import json
import threading
import time

import pytest

from core import errors, llm
from core.effects import Effect
from core.errors import ErrorKind
from tests.unit.agent_harness import history_is_valid, tool_results


@pytest.mark.parametrize("result,kind", [
    ({"ok": False, "denied": True, "error": "x"}, ErrorKind.DENIED),
    ({"ok": False, "elevated": True, "error": "x"}, ErrorKind.ELEVATION),
    ({"ok": False, "timed_out": True, "error": "x"}, ErrorKind.TIMEOUT),
    ({"ok": False, "skipped": True, "error": "x"}, ErrorKind.STOPPED),
    ({"ok": False, "error": "No window titled 'Foo' was found"}, ErrorKind.NOT_FOUND),
    ({"ok": False, "error": "server busy, try again"}, ErrorKind.TRANSIENT),
    ({"ok": False, "error": "the command is on the denylist and was refused"}, ErrorKind.SAFETY_REFUSED),
    ({"ok": False, "error": "Playwright is not installed"}, ErrorKind.UNAVAILABLE),
    ({"ok": False, "error_kind": "tool_bug", "error": "busy"}, ErrorKind.TOOL_BUG),   # structured beats words
    ({"ok": False, "error": "it went sideways"}, ErrorKind.UNKNOWN),
])
def test_classification(result, kind):
    assert errors.classify(result) == kind


def test_exceptions_are_classified():
    assert errors.classify(exc=TimeoutError()) == ErrorKind.TIMEOUT
    assert errors.classify(exc=FileNotFoundError()) == ErrorKind.NOT_FOUND
    assert errors.classify(exc=ZeroDivisionError()) == ErrorKind.TOOL_BUG


def test_only_a_transient_failure_of_a_read_is_retryable():
    assert errors.retryable(ErrorKind.TRANSIENT, Effect.OBSERVE)
    assert not errors.retryable(ErrorKind.TRANSIENT, Effect.INTERACT)
    assert not errors.retryable(ErrorKind.TIMEOUT, Effect.OBSERVE), "a hung call is abandoned, not killed"


def test_a_timed_out_action_may_still_complete():
    out = errors.annotate({"ok": False, "timed_out": True, "error": "x"}, Effect.INTERACT)
    assert out["may_still_complete"] and out["retryable"] is False
    assert errors.annotate({"ok": True}, Effect.INTERACT) == {"ok": True}


def test_dispatch_types_failures_and_tool_bugs(scripted):
    def broken(name_or_path, argument=""):
        return {}["missing"]                                  # a bug inside the tool
    eva, _, _ = scripted(tools={"launch_app": broken})
    eva.gate.begin_turn()
    r = eva.dispatch("launch_app", {"name_or_path": "x"})
    assert r["ok"] is False and r["error_kind"] == "tool_bug" and r["retryable"] is False


def test_a_typeerror_inside_the_tool_is_a_bug_not_wrong_arguments(scripted):
    def broken(name_or_path, argument=""):
        return len(5)                                        # TypeError from the body, args were fine
    eva, _, _ = scripted(tools={"launch_app": broken})
    eva.gate.begin_turn()
    r = eva.dispatch("launch_app", {"name_or_path": "x"})
    assert r["error_kind"] == "tool_bug"


def test_a_repeated_final_line_is_silence_not_a_stop(scripted):
    eva, said, _ = scripted(("I'll check the time.", [("get_current_time", {})]), ("I'll check the time.", []),
                            tools={"get_current_time": lambda: {"ok": True, "time": "10:00"}})
    assert eva.handle("time?", "voice") is None and said == ["I'll check the time."]
    assert not any("stopped and abandoned" in str(m.get("content")) for m in eva.messages)


def test_a_stop_is_still_recorded_as_a_stop(scripted):
    eva, _, _ = scripted(("", [("get_current_time", {})]),
                         tools={"get_current_time": lambda: {"ok": True}})
    assert eva.handle("time?", "voice", should_abort=lambda: True) is None
    assert eva.messages[-1]["content"] == "[Task was stopped and abandoned by the user]"


def test_malformed_arguments_get_an_argument_error_and_the_turn_continues(scripted):
    ran = []
    bad = {"content": "", "reasoning_content": None, "reasoning_leak": False, "provider_error": False,
           "tool_calls": [{"id": "x1", "name": "launch_app", "args": {}, "args_error": '{"name_or_path": "note'}]}
    eva, _, calls = scripted(bad, ("", [("launch_app", {"name_or_path": "notepad"})]), ("Open.", []),
                             tools={"launch_app": lambda name_or_path, argument="": ran.append(name_or_path) or {"ok": True}})
    assert eva.handle("open notepad", "chat") == "Open."
    first = tool_results(eva.messages)[0]
    assert first["error_kind"] == "argument" and "not valid JSON" in first["error"] and ran == ["notepad"]
    history_is_valid(eva.messages)


def test_a_crash_with_nothing_run_rolls_back(scripted):
    eva, _, _ = scripted(RuntimeError("network down"))
    with pytest.raises(RuntimeError):
        eva.handle("hi", "chat")
    assert eva.messages == []


def test_a_crash_after_actions_keeps_the_record_and_ends_it(scripted):
    moved = []
    eva, _, calls = scripted(("", [("get_current_time", {})]), RuntimeError("network down"), ("Hello!", []),
                             tools={"get_current_time": lambda: moved.append(1) or {"ok": True}})
    with pytest.raises(RuntimeError):
        eva.handle("what time is it", "chat")
    assert eva.messages[-1]["role"] == "assistant" and "after these actions" in eva.messages[-1]["content"]
    assert "get_current_time" in eva.messages[-1]["content"]
    history_is_valid(eva.messages)
    # the next, unrelated request is answered on its own: no stranded request before it
    assert eva.handle("say hello", "chat") == "Hello!"
    sent = calls[-1]["messages"]
    assert sent[-1]["content"].endswith("say hello") and sent[-2]["role"] == "assistant"


def test_a_crash_in_the_middle_of_a_batch_answers_every_call(scripted, monkeypatch):
    eva, _, _ = scripted(("", [("get_current_time", {}), ("get_current_time", {})]),
                         tools={"get_current_time": lambda: {"ok": True}})
    n = {"i": 0}
    real = eva._note_progress

    def boom(*a):
        n["i"] += 1
        if n["i"] == 1:
            raise RuntimeError("bug between two calls")
        return real(*a)
    monkeypatch.setattr(eva, "_note_progress", boom)
    with pytest.raises(RuntimeError):
        eva.handle("time twice", "chat")
    history_is_valid(eva.messages)
    results = tool_results(eva.messages)
    assert results[0]["ok"] and results[1]["skipped"]


def test_forced_final_answer_failure_falls_back_to_an_honest_summary(scripted):
    from core import agent as agent_mod
    rounds = [("", [("get_current_time", {})])] * (agent_mod.MAX_TOOL_ROUNDS + 1) + [RuntimeError("boom")]
    eva, _, _ = scripted(*rounds, tools={"get_current_time": lambda: {"ok": True}})
    reply = eva.handle("loop", "chat")
    assert "could not finish" in reply and "get current time" in reply


def test_a_stop_ends_a_retry_wait_at_once():
    stop = {"now": False}
    llm.set_abort(lambda: "stop requested" if stop["now"] else None)
    threading.Timer(0.1, lambda: stop.update(now=True)).start()
    t = time.monotonic()
    try:
        with pytest.raises(llm.Aborted):
            llm.abortable_sleep(20)
    finally:
        llm.set_abort(None)
    assert time.monotonic() - t < 1.0


def test_malformed_and_nameless_calls_from_the_stream(monkeypatch):
    import types
    import providers

    def chunk(idx, name=None, args=None, id_=None):
        fn = types.SimpleNamespace(name=name, arguments=args)
        tc = types.SimpleNamespace(index=idx, id=id_, function=fn)
        return types.SimpleNamespace(choices=[types.SimpleNamespace(delta=types.SimpleNamespace(
            content=None, tool_calls=[tc], reasoning_content=None))])
    chunks = [chunk(0, "launch_app", '{"name_or_path": "no', "a"), chunk(1, None, '{}', "b")]
    client = types.SimpleNamespace(chat=types.SimpleNamespace(completions=types.SimpleNamespace(
        create=lambda **kw: iter(chunks))))
    monkeypatch.setitem(llm._CLIENT, "c", client)
    monkeypatch.setattr(llm, "_client", lambda ref=None: client)
    out = llm._call_model([{"role": "user", "content": "x"}], "sys", [{"type": "function"}])
    assert [tc["name"] for tc in out["tool_calls"]] == ["launch_app"]
    assert out["tool_calls"][0]["args_error"].startswith('{"name_or_path"')
    assert providers
