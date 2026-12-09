"""Whole turns through the real agent loop, driven by a scripted model."""
from tests.unit.agent_harness import history_is_valid


def test_one_step_task(scripted):
    ran = []
    eva, said, calls = scripted(("Opening Notepad now.", [("launch_app", {"name_or_path": "notepad"})]),
                                ("Notepad is open.", []),
                                tools={"launch_app": lambda name_or_path, argument="": ran.append(name_or_path) or {"ok": True}})
    assert eva.handle("open notepad", "voice") == "Notepad is open."
    assert ran == ["notepad"] and said == ["Opening Notepad now."] and len(calls) == 2
    history_is_valid(eva.messages)
