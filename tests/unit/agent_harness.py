"""Whole-turn tests with a scripted model (the same pattern as run_checks.py's _script/_eva).

The model is replaced by a queue of rounds, each (content, [(tool, args), ...]); the
listed tools are replaced by fakes and restored afterwards. Nothing touches the
screen, the network or the person's real files.
"""
import json
import os
import tempfile

_ORIGINAL_FNS = {}


class FakeProbe:
    def __init__(self, elem="", title="Untitled - Notepad"):
        self.elem, self.title = elem, title

    def element_text(self, wh, eid):
        return self.elem

    def window_title(self, wh=None):
        return self.title

    def file_size(self, p):
        return 1234 if os.path.exists(p) else None

    def process_name(self, pid):
        return "chrome.exe"


def _isolate():
    """Once per process: no real windows, no real undo journal, ordinary (not admin) windows."""
    if getattr(_isolate, "done", False):
        return
    _isolate.done = True
    try:
        import structure
        structure._TESTING["off"] = True
    except Exception:
        pass
    try:
        from core import checkpoints
        d = tempfile.mkdtemp(prefix="eva-tests-cp-")
        checkpoints.root = lambda: d
    except Exception:
        pass
    try:
        import core.elevation as elevation
        elevation.window_elevated = lambda hwnd: False
    except Exception:
        pass


def script(*rounds):
    """A fake llm.call. Each round is (content, [(tool, args), ...]), or a dict returned as is,
    or an Exception instance that is raised."""
    calls = []
    queue = list(rounds)

    def call(messages, system_prompt, tools, attempts=5):
        calls.append({"messages": [dict(m) for m in messages], "tools": tools, "prompt": system_prompt})
        item = queue.pop(0) if queue else ("", [])
        if isinstance(item, BaseException):
            raise item
        if isinstance(item, dict):
            return item
        content, tcs = item
        return {"content": content, "reasoning_content": None, "reasoning_leak": False,
                "provider_error": False,
                "tool_calls": [{"id": f"c{len(calls)}_{i}", "name": n, "args": a} for i, (n, a) in enumerate(tcs)]}
    return call, calls


def make_agent(tools, approve=lambda req: "once", probe=None):
    """An Agent whose listed tools are fakes (every other tool restored to its real function)."""
    _isolate()
    import permissions
    import core.toolset as decl
    from core import registry
    from core.agent import Agent
    assert decl
    for name, fn in _ORIGINAL_FNS.items():
        registry.get(name).fn = fn
    for name, fn in tools.items():
        _ORIGINAL_FNS.setdefault(name, registry.get(name).fn)
        registry.get(name).fn = fn
    eva = Agent(permissions.PermissionGate(approve, probe or FakeProbe()))
    said = []
    eva.on_say = said.append
    return eva, said


def restore():
    from core import registry
    for name, fn in _ORIGINAL_FNS.items():
        registry.get(name).fn = fn


def tool_results(messages):
    return [json.loads(m["content"]) for m in messages if m["role"] == "tool"]


def history_is_valid(messages):
    pending = set()
    for m in messages:
        if m["role"] == "assistant" and m.get("tool_calls"):
            assert not pending, f"tool calls left unanswered: {pending}"
            pending = {tc["id"] for tc in m["tool_calls"]}
        elif m["role"] == "tool":
            assert m["tool_call_id"] in pending, "a tool result with no matching call"
            pending.discard(m["tool_call_id"])
    assert not pending, f"tool calls left unanswered: {pending}"
