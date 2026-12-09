"""The body is told what happened, never how to move (core/inner_state.py)."""
import re

from core import inner_state
from core.effects import Effect


def test_tool_start_carries_where_she_will_act():
    ev = inner_state.tool_started("click_coords", {"x": 1700, "y": 300}, Effect.INTERACT)
    assert ev == {"kind": "tool_start", "effect": "INTERACT", "x": 1700, "y": 300}
    assert inner_state.tool_started("update_plan", {}) is None, "bookkeeping is not an event"


def test_failures_are_weighed_by_kind():
    bug = inner_state.tool_finished("x", {}, {"ok": False, "error_kind": "tool_bug"})
    no = inner_state.tool_finished("x", {}, {"ok": False, "error_kind": "denied"})
    assert bug["severity"] > no["severity"] > 0
    assert inner_state.tool_finished("x", {}, {"ok": False, "error_kind": "stopped"}) is None
    assert inner_state.tool_finished("x", {}, {"ok": False, "skipped": True}) is None
    assert inner_state.tool_finished("x", {}, {"ok": True, "verified": True}) == {
        "kind": "tool_result", "ok": True, "verified": True}
    for sev in inner_state.SEVERITY.values():
        assert 0 <= sev <= 1


def test_task_end_carries_its_size():
    assert inner_state.task_ended({"status": "done", "steps": [1, 2, 3]}) == {
        "kind": "task_end", "status": "done", "size": 3}
    assert inner_state.task_ended({"status": "running"}) is None


def test_every_event_kind_python_sends_is_one_the_page_knows():
    page = open("web/avatar_3d.html", encoding="utf-8").read()
    body = page[page.index("window.appraise = function"):page.index("window.getInner")]
    known = set(re.findall(r"kind === '(\w+)'", body))
    sent = {"tool_start", "tool_result", "task_end", "thinking", "heard", "praise"}
    assert sent <= known, sent - known


def test_the_layer_is_off_by_default_and_has_a_setting():
    import config
    import settings_store
    assert config.EVA_EXPRESSIVE is False
    assert any(s["key"] == "EVA_EXPRESSIVE" for s in settings_store.SETTINGS)


def test_the_agent_announces_each_call_before_it_runs(scripted):
    seen = []
    eva, _, _ = scripted(("", [("get_current_time", {})]), ("Ten.", []),
                         tools={"get_current_time": lambda: seen.append("ran") or {"ok": True}})
    eva.tool_starters.append(lambda name, args: seen.append(("start", name)))
    eva.handle("time", "chat")
    assert seen == [("start", "get_current_time"), "ran"]
