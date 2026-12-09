"""Eva core -- her working plan for a task of several outcomes: milestones, not a script.

Why this is not HANDOFF §58 again. §58 planned the ACTIONS up front and the owner rejected it
("decides beforehand what it needs to do instead of seeing and doing"); §59 went back to looking
before every step. This plan holds only the OUTCOMES the task needs ("the report is saved as PDF",
"the meeting is in the calendar"), each with how she will know it is done. Which action comes next
is still decided step by step from what she sees, and she revises the milestones whenever what she
sees changes things. It is optional: a turn without one behaves exactly as before.

What the plan adds:
  * the prompt shows where she is (done with evidence / current / still to do / failed), instead of
    the last six tool names;
  * a milestone counts as done only with EVIDENCE gathered by code: an action that succeeded and was
    verified, or a later look at the same kind of surface. Her own word is not enough;
  * evidence-backed milestones earn more tool rounds (core/agent.py), so a long task that is really
    progressing is not cut off at a fixed count, and one that is not still is;
  * repeated failure of a milestone asks her to re-plan, a bounded number of times.

Pure: no Qt, no Windows.
"""
from dataclasses import dataclass, field

from core.effects import Effect

MAX_MILESTONES = 8
MAX_REPLANS = 3
FAILS_BEFORE_REPLAN = 2
ROUNDS_PER_MILESTONE = 3
MAX_EARNED_ROUNDS = 18

# Observations that say nothing about the task's progress: they never count as evidence.
CHEAP = {"get_current_time", "recall", "eva_health", "use_tools", "update_plan", "find_skill",
         "load_skill", "read_skill_file", "failed_tasks", "get_screen_size", "get_idle_seconds"}

PENDING, ACTIVE, DONE, FAILED, DROPPED = "pending", "active", "done", "failed", "dropped"


@dataclass
class Milestone:
    id: int
    goal: str
    done_when: str = ""
    status: str = PENDING
    evidence: str = ""
    verified: bool = False
    fails: int = 0
    since: int = 0                        # index into the turn's results when it became current
    replan_asked: bool = False

    def line(self) -> str:
        mark = {DONE: "[done]", ACTIVE: "[now]", FAILED: "[failed]", DROPPED: "[dropped]"}.get(self.status, "[ ]")
        text = f"{mark} {self.id}. {self.goal}"
        if self.status in (PENDING, ACTIVE) and self.done_when:
            text += f" (done when: {self.done_when})"
        if self.status == DONE:
            text += f" -- {self.evidence}" if self.verified else " -- claimed, NOT yet confirmed: look before relying on it"
        if self.status == FAILED and self.evidence:
            text += f" -- {self.evidence}"
        return text


@dataclass
class TaskPlan:
    goal: str = ""
    milestones: list = field(default_factory=list)
    revision: int = 0
    replans: int = 0
    _next_id: int = 1

    # ---- what the model sends (update_plan) --------------------------------------------------
    def apply(self, update: dict, results: list, surface_of=None) -> dict:
        """update: {milestones: ["goal | done when ...", ...], done: id, failed: id, why, drop: id}.
        results: the turn's (tool, effect, result) so far. Returns the tool's result."""
        update = update or {}
        notes = []
        new = update.get("milestones")
        if new:
            if isinstance(new, str):
                new = [new]
            kept = [m for m in self.milestones if m.status in (DONE, FAILED)]
            fresh = []
            for item in list(new)[:MAX_MILESTONES]:
                goal, done_when = _split(item)
                if not goal:
                    continue
                fresh.append(Milestone(id=self._next_id, goal=goal[:160], done_when=done_when[:160]))
                self._next_id += 1
            if not fresh:
                return {"ok": False, "error": "give at least one milestone: 'what to achieve | how you will know'"}
            if self.milestones:
                self.revision += 1
            self.milestones = (kept + fresh)[-MAX_MILESTONES:]
            if len(new) > MAX_MILESTONES:
                notes.append(f"only {MAX_MILESTONES} milestones are kept: plan outcomes, not individual clicks")
        for key in ("done", "failed", "drop"):
            if update.get(key) in (None, "", 0):
                continue
            m = self.get(update.get(key))
            if m is None:
                return {"ok": False, "error": f"there is no milestone {update.get(key)!r}", "plan": self.lines()}
            if key == "done":
                m.status = DONE
                m.verified, m.evidence = self.evidence_for(m, results, surface_of)
                if not m.verified:
                    notes.append(f"milestone {m.id} is marked done, but nothing has confirmed it yet: "
                                 f"{m.evidence}. Look before you report it")
            elif key == "failed":
                m.status = FAILED
                m.evidence = str(update.get("why") or "")[:160]
            else:
                m.status = DROPPED
        self._advance(len(results))
        out = {"ok": True, "plan": self.lines()}
        if notes:
            out["note"] = "; ".join(notes)
        return out

    def get(self, mid):
        try:
            mid = int(mid)
        except (TypeError, ValueError):
            return None
        return next((m for m in self.milestones if m.id == mid), None)

    def current(self):
        return next((m for m in self.milestones if m.status == ACTIVE), None)

    def _advance(self, at):
        if self.current() is None:
            nxt = next((m for m in self.milestones if m.status == PENDING), None)
            if nxt is not None:
                nxt.status, nxt.since = ACTIVE, at

    # ---- what the code sees ----------------------------------------------------------------
    def evidence_for(self, m, results, surface_of=None):
        """(verified, why) for milestone m, from the results since it became current.
        Verified when its last action succeeded AND either verified itself or was followed by a look at
        the same kind of surface. A milestone with no action needs one real (not CHEAP) observation."""
        window = list(results[m.since:])
        surface_of = surface_of or (lambda name: "")
        acting = [(n, r) for n, eff, r in window
                  if eff != Effect.OBSERVE and not (isinstance(r, dict) and r.get("skipped"))]
        if acting:
            idx = max(i for i, (n, eff, r) in enumerate(window)
                      if eff != Effect.OBSERVE and not (isinstance(r, dict) and r.get("skipped")))
            name, r = window[idx][0], window[idx][2]
            if not (isinstance(r, dict) and r.get("ok")):
                return False, f"its last action ({name}) did not succeed"
            if r.get("verified") is True:
                return True, f"{name} verified it"
            want = surface_of(name)
            for n2, eff2, r2 in window[idx + 1:]:
                if (eff2 == Effect.OBSERVE and n2 not in CHEAP and isinstance(r2, dict) and r2.get("ok")
                        and (not want or surface_of(n2) == want)):
                    return True, f"{name}, then confirmed with {n2}"
            return False, f"{name} ran but nothing has looked at the result since"
        looks = [n for n, eff, r in window
                 if eff == Effect.OBSERVE and n not in CHEAP and isinstance(r, dict) and r.get("ok")]
        if looks:
            return True, f"found with {looks[-1]}"
        return False, "no step since it began shows it"

    def note_result(self, name, effect, result, at):
        """Every finished call: an acting failure counts against the current milestone. Returns a REPLAN
        note when it has failed FAILS_BEFORE_REPLAN times (once per milestone, MAX_REPLANS per turn)."""
        m = self.current()
        if m is None or effect == Effect.OBSERVE or not isinstance(result, dict) or result.get("skipped"):
            return None
        if result.get("ok") is not False:
            return None
        m.fails += 1
        if m.fails < FAILS_BEFORE_REPLAN or m.replan_asked:
            return None
        m.replan_asked = True
        return self.replan_note(f"milestone {m.id} (\"{m.goal}\") failed {m.fails} times; last: "
                                f"{str(result.get('error') or 'failed')[:120]}")

    def replan_note(self, why):
        if self.replans >= MAX_REPLANS:
            return (f"[system] {why}. You have already re-planned {self.replans} times: stop trying new "
                    "routes and tell the person plainly what is done (with evidence) and what is blocking you.")
        self.replans += 1
        return (f"[system] REPLAN: {why}. Do not repeat what failed. Look at what is actually there, then "
                "revise the plan with update_plan (a different route to the same outcome, or drop what "
                "cannot be done) and continue.")

    def earned_rounds(self) -> int:
        verified = sum(1 for m in self.milestones if m.status == DONE and m.verified)
        return min(MAX_EARNED_ROUNDS, ROUNDS_PER_MILESTONE * verified)

    # ---- what people and the prompt see --------------------------------------------------------
    def lines(self):
        return [m.line() for m in self.milestones]

    def render_for_prompt(self) -> str:
        if not self.milestones:
            return ""
        head = "YOUR PLAN (outcomes, not clicks; revise it with update_plan whenever what you see changes it)"
        if self.revision:
            head += f", revision {self.revision}"
        return head + ":\n" + "\n".join(self.lines())

    def summary(self) -> str:
        done = [m for m in self.milestones if m.status == DONE and m.verified]
        open_ = [m for m in self.milestones if m.status in (PENDING, ACTIVE)]
        failed = [m for m in self.milestones if m.status == FAILED]
        parts = []
        if done:
            parts.append("done: " + "; ".join(m.goal for m in done))
        if failed:
            parts.append("could not: " + "; ".join(m.goal for m in failed))
        if open_:
            parts.append("still to do: " + "; ".join(m.goal for m in open_))
        return ". ".join(parts)

    def to_card(self):
        return [{"id": m.id, "goal": m.goal, "status": m.status, "verified": m.verified} for m in self.milestones]


def _split(item):
    if isinstance(item, dict):
        return str(item.get("goal") or item.get("intent") or "").strip(), str(item.get("done_when") or
                                                                              item.get("expect") or "").strip()
    text = " ".join(str(item or "").split())
    for sep in (" | ", "|", " -- done when ", "; done when "):
        if sep in text:
            goal, done_when = text.split(sep, 1)
            return goal.strip(), done_when.replace("done when", "", 1).strip(" :")
    return text, ""
