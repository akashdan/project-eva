"""After a failure: retry only what is safe to retry, suggest other routes, never re-ask a 'no'."""
from core import recovery
from core.effects import Effect
from core.errors import ErrorKind


def _run(name, effect, kind, rerun_result=None):
    ran = []
    first = {"ok": False, "error": "x", "error_kind": kind.value}
    out = recovery.after_failure(name, {}, effect, first,
                                 rerun=lambda: ran.append(1) or (rerun_result or {"ok": True}),
                                 wait=lambda s: None)
    return out, ran


def test_a_transient_failure_of_a_read_is_retried_once():
    out, ran = _run("list_windows", Effect.OBSERVE, ErrorKind.TRANSIENT)
    assert ran == [1] and out["ok"] and out["retried"] == 1


def test_an_action_is_never_retried_automatically():
    for kind in ErrorKind:
        _, ran = _run("move_file", Effect.MODIFY, kind)
        assert ran == []
        _, ran = _run("click_coords", Effect.INTERACT, kind)
        assert ran == []


def test_a_timeout_is_never_retried():
    _, ran = _run("list_windows", Effect.OBSERVE, ErrorKind.TIMEOUT)
    assert ran == []


def test_tools_that_retry_inside_are_not_retried_again():
    _, ran = _run("look_at_screen", Effect.OBSERVE, ErrorKind.TRANSIENT)
    assert ran == []


def test_a_stop_during_the_wait_keeps_the_first_answer():
    def wait(s):
        raise RuntimeError("stopped")
    out = recovery.after_failure("list_windows", {}, Effect.OBSERVE,
                                 {"ok": False, "error_kind": "transient", "error": "busy"},
                                 rerun=lambda: {"ok": True}, wait=wait)
    assert out["ok"] is False


def test_other_routes_are_suggested_not_taken():
    out, ran = _run("locate_on_screen", Effect.OBSERVE, ErrorKind.NOT_FOUND)
    assert ran == [] and "ui_tree" in out["recovery"]["try_instead"]


def test_a_no_is_never_routed_around():
    out, ran = _run("browser_act", Effect.INTERACT, ErrorKind.DENIED)
    assert ran == [] and "recovery" not in out


# ---- through the agent ----------------------------------------------------------------------------
def test_a_declined_call_is_not_asked_again_in_the_same_task(scripted):
    asked = []
    eva, _, _ = scripted(tools={"move_file": lambda source, destination: {"ok": True}},
                         approve=lambda req: asked.append(req) or "deny")
    eva.gate.begin_turn()
    first = eva.dispatch("move_file", {"source": "a", "destination": "b"})
    again = eva.dispatch("move_file", {"source": "a", "destination": "b"})
    assert first["denied"] and again["denied"] and "already declined" in again["error"]
    assert len(asked) == 1, "the person is not asked twice"
    other = eva.dispatch("move_file", {"source": "c", "destination": "d"})
    assert other["denied"] and len(asked) == 2, "a different call is still asked about"


def test_new_words_from_the_person_clear_the_refusals(scripted):
    asked = []
    eva, _, _ = scripted(tools={"move_file": lambda source, destination: {"ok": True}},
                         approve=lambda req: asked.append(req) or "deny")
    eva.gate.begin_turn()
    eva.dispatch("move_file", {"source": "a", "destination": "b"})
    pending = [("ok, go ahead and move it", "voice")]
    eva._take_interjections = lambda: [pending.pop()] if pending else []
    eva._fold_in_interjections()
    eva.dispatch("move_file", {"source": "a", "destination": "b"})
    assert len(asked) == 2
