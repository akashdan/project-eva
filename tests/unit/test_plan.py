"""Milestone planning: revisable outcomes, evidence-backed progress, bounded re-planning."""
from core import plan as plan_mod
from core.effects import Effect
from core.plan import TaskPlan
from tests.unit.agent_harness import history_is_valid, tool_results

SURF = {"write_file": "files", "list_folder": "files", "click_coords": "screen", "look_at_screen": "screen",
        "read_window_text": "window"}.get


def surface(name):
    return SURF(name, "")


def test_milestones_are_created_capped_and_revised():
    p = TaskPlan()
    out = p.apply({"milestones": [f"m{i} | check {i}" for i in range(12)]}, [], surface)
    assert out["ok"] and len(p.milestones) == plan_mod.MAX_MILESTONES and "only 8" in out["note"]
    assert p.current().id == 1 and p.milestones[0].done_when == "check 0"
    p.apply({"milestones": ["a different route | it shows"]}, [], surface)
    assert p.revision == 1 and [m.goal for m in p.milestones] == ["a different route"]


def test_done_needs_evidence_from_code_not_her_word():
    p = TaskPlan()
    p.apply({"milestones": ["save the report | the file exists"]}, [], surface)
    results = [("write_file", Effect.MODIFY, {"ok": True})]
    out = p.apply({"done": 1}, results, surface)
    assert not p.milestones[0].verified and "nothing has confirmed" in out["note"]
    assert p.earned_rounds() == 0
    results.append(("list_folder", Effect.OBSERVE, {"ok": True}))
    p.apply({"done": 1}, results, surface)
    assert p.milestones[0].verified and p.earned_rounds() == plan_mod.ROUNDS_PER_MILESTONE


def test_a_cheap_or_unrelated_look_is_not_evidence():
    p = TaskPlan()
    p.apply({"milestones": ["click save | saved"]}, [], surface)
    results = [("click_coords", Effect.INTERACT, {"ok": True}),
               ("get_current_time", Effect.OBSERVE, {"ok": True}),
               ("list_folder", Effect.OBSERVE, {"ok": True})]          # files, not the screen it acted on
    p.apply({"done": 1}, results, surface)
    assert not p.milestones[0].verified


def test_a_self_verified_action_is_evidence():
    p = TaskPlan()
    p.apply({"milestones": ["open it"]}, [], surface)
    p.apply({"done": 1}, [("click_coords", Effect.INTERACT, {"ok": True, "verified": True})], surface)
    assert p.milestones[0].verified


def test_a_failed_last_action_is_not_done():
    p = TaskPlan()
    p.apply({"milestones": ["open it"]}, [], surface)
    p.apply({"done": 1}, [("click_coords", Effect.INTERACT, {"ok": False, "error": "x"})], surface)
    assert not p.milestones[0].verified


def test_two_failures_ask_for_a_replan_once_and_replans_are_capped():
    p = TaskPlan()
    p.apply({"milestones": ["a", "b", "c", "d", "e"]}, [], surface)
    bad = {"ok": False, "error": "no such button"}
    assert p.note_result("click_coords", Effect.INTERACT, bad, 1) is None
    note = p.note_result("click_coords", Effect.INTERACT, bad, 2)
    assert note.startswith("[system] REPLAN") and "no such button" in note
    assert p.note_result("click_coords", Effect.INTERACT, bad, 3) is None, "asked once per milestone"
    for mid in (2, 3, 4):
        p.apply({"failed": mid - 1}, [], surface)
        p.note_result("x", Effect.INTERACT, bad, 0)
        last = p.note_result("x", Effect.INTERACT, bad, 0)
    assert "already re-planned 3 times" in last


def test_earned_rounds_are_capped():
    p = TaskPlan()
    p.apply({"milestones": [str(i) for i in range(8)]}, [], surface)
    for m in p.milestones:
        m.status, m.verified = plan_mod.DONE, True
    assert p.earned_rounds() == plan_mod.MAX_EARNED_ROUNDS


# ---- through the real agent loop ----------------------------------------------------------------------
def test_the_plan_replaces_the_tool_list_in_her_context_and_is_not_evidence(scripted):
    eva, _, calls = scripted(
        ("", [("update_plan", {"milestones": ["know the time | a clock was read"]}), ("get_current_time", {})]),
        ("", [("update_plan", {"done": 1})]),
        ("It is ten.", []),
        tools={"get_current_time": lambda: {"ok": True, "time": "10:00"}})
    assert eva.handle("what time is it", "chat") == "It is ten."
    assert "YOUR PLAN" in calls[1]["prompt"] and "MULTI-STEP PROGRESS" not in calls[1]["prompt"]
    assert [n for n, _ in eva.turn.tools] == ["get_current_time"], "update_plan is bookkeeping, not a step"
    history_is_valid(eva.messages)


def test_without_a_plan_nothing_changes(scripted):
    eva, _, calls = scripted(("", [("get_current_time", {})]), ("Ten.", []),
                             tools={"get_current_time": lambda: {"ok": True}})
    eva.handle("time", "chat")
    assert "MULTI-STEP PROGRESS" in calls[1]["prompt"] and "YOUR PLAN" not in calls[1]["prompt"]


def test_repeated_failure_of_a_milestone_injects_one_replan_note(scripted):
    bad = lambda name_or_path, argument="": {"ok": False, "error": "no such app"}   # noqa: E731
    eva, _, calls = scripted(
        ("", [("update_plan", {"milestones": ["open the editor | its window shows"]}),
              ("launch_app", {"name_or_path": "edt"}), ("launch_app", {"name_or_path": "edtr"})]),
        ("I could not open it.", []),
        tools={"launch_app": bad})
    eva.handle("open my editor", "chat")
    notes = [m["content"] for m in calls[1]["messages"] if m["role"] == "user" and "REPLAN" in str(m["content"])]
    assert len(notes) == 1


def test_verified_milestones_earn_rounds_her_claims_do_not(scripted):
    from core import agent as agent_mod
    n = agent_mod.MAX_TOOL_ROUNDS
    # a claimed-but-unverified milestone each round: no extra rounds
    rounds = [("", [("update_plan", {"milestones": [f"step {i}"]}), ("launch_app", {"name_or_path": "x"}),
                    ("update_plan", {"done": i + 1})]) for i in range(n + 1)] + [("Stopped.", [])]
    eva, _, calls = scripted(*rounds, tools={"launch_app": lambda name_or_path, argument="": {"ok": True}})
    eva.handle("many things", "chat")
    assert len(calls) == n + 2


def test_the_card_carries_the_plan(scripted):
    eva, _, _ = scripted(("", [("update_plan", {"milestones": ["a | b"]}), ("launch_app", {"name_or_path": "x"})]),
                         ("ok", []), tools={"launch_app": lambda name_or_path, argument="": {"ok": True}})
    cards = []
    eva.on_task_card = lambda card, final: cards.append(card)
    eva.handle("do a and b", "chat")
    assert any(c.get("plan") and c["plan"][0]["goal"] == "a" for c in cards)


def test_the_wall_clock_is_checked_between_rounds(scripted, monkeypatch):
    import config
    import time
    monkeypatch.setattr(config, "TASK_MAX_SECONDS", 0.2, raising=False)
    eva, _, calls = scripted(("", [("get_current_time", {})]), ("", [("get_current_time", {})]),
                             ("I ran out of time.", []),
                             tools={"get_current_time": lambda: time.sleep(0.3) or {"ok": True}})
    assert eva.handle("time", "chat") == "I ran out of time."
    results = tool_results(eva.messages)
    assert len(results) == 1 and results[0]["ok"], "the running tool finished; the next round never started"
