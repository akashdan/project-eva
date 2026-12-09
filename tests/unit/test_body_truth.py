"""The body reports the truth, and every feeling the page knows can reach it."""
import re
import threading

from core import presence_impl, registry


class _FakeAvatar:
    def __init__(self, finish):
        self.finish = finish

    def jump(self, n, on_done=None):
        if self.finish:
            on_done()


def _play(avatar, **args):
    import core.toolset  # noqa: F401  (declares the tools)
    keep = registry.get("play_animation").fn
    try:
        presence_impl.bind_presence(avatar, lambda fn: fn(), lambda fn: fn())
        return registry.get("play_animation").fn(**args)
    finally:
        registry.get("play_animation").fn = keep


def test_jump_that_never_finishes_is_not_reported_as_done(monkeypatch):
    monkeypatch.setattr(presence_impl, "JUMP_WAIT_BASE", -1.25)      # 0.05 s for one jump
    r = _play(_FakeAvatar(finish=False), name="jump")
    assert r["ok"] is False and "did not finish" in r["error"]


def test_jump_that_finishes_is_reported():
    r = _play(_FakeAvatar(finish=True), name="jump", times=2)
    assert r["ok"] is True and r["jumps"] == 2


def _page():
    return open("web/avatar_3d.html", encoding="utf-8").read()


def test_every_page_reaction_passes_the_python_side():
    import ast
    src = open("avatar_ui.py", encoding="utf-8").read()
    py = set(ast.literal_eval(re.search(r"EMOTES = (\([^)]*\))", src).group(1)))
    js = set(re.findall(r"'(\w+)'", re.search(r"const known = \[([^\]]*)\]", _page()).group(1)))
    assert py == js


def test_every_feeling_word_maps_to_a_reaction_the_body_accepts():
    import ast
    from core import feeling
    src = open("avatar_ui.py", encoding="utf-8").read()
    py = set(ast.literal_eval(re.search(r"EMOTES = (\([^)]*\))", src).group(1)))
    for word, (_e, _m, reaction, _s) in feeling.LEXICON.items():
        assert reaction is None or reaction in py, f"[{word}] -> {reaction!r} would never reach the body"


def test_a_failed_step_does_not_put_the_body_in_the_error_state(scripted):
    states = []
    eva, _, _ = scripted(("", [("get_current_time", {})]), ("It failed.", []),
                         tools={"get_current_time": lambda: {"ok": False, "error": "clock broken"}})
    eva._on_state = lambda kind, detail="": states.append(kind)
    eva.handle("time?", "chat")
    assert "error" not in states
