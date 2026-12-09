"""What every model call carries: the system prompt plus the tool schemas offered.

Measured 2026-12-09 before the planning work: prompt 19,820 + schemas 21,065 = 40,885
characters (HANDOFF §60's "about 21,100 per call" is the schema part). Every character is
paid on every call, so growth must be deliberate: raise CEILING only with a reason.
"""
import json

from tests.unit import agent_harness as h

BASELINE = 40_885
CEILING = BASELINE + 700        # update_plan's schema (core/plan.py), net of prompt lines it replaced


def _sizes():
    eva, _ = h.make_agent({})
    eva.gate.begin_turn()
    eva.toolbox.new_turn(eva._live_groups())
    from core import prompt
    return len(prompt.build("")), len(json.dumps(eva.tool_schemas()))


def test_prompt_and_schemas_stay_within_budget():
    p, s = _sizes()
    assert p + s <= CEILING, f"prompt {p} + schemas {s} = {p + s} > {CEILING}"
