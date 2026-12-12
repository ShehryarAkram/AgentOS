"""
Pipeline v5 — Pauseable, resumable, with per-step feedback
Each step yields a PAUSE event after completion.
The Flask route waits for a /api/pipeline/continue call before proceeding.
Uses threading.Event to block between steps.
"""

import json, re, threading
from agents.specialists import RouterAgent, AGENT_REGISTRY


class PipelineSession:
    """Holds state for one active pipeline run"""
    def __init__(self, run_id):
        self.run_id   = run_id
        self.plan     = None
        self.steps    = []
        self.current  = 0          # index into steps
        self.context  = []         # accumulated context strings
        self.status   = "idle"     # idle / running / paused / done / error
        self._resume  = threading.Event()
        self._feedback = ""
        self._skip    = False
        self._redo    = False

    def pause(self):
        self.status = "paused"
        self._resume.clear()

    def resume(self, feedback=""):
        self._feedback = feedback
        self._redo     = bool(feedback)
        self._skip     = False
        self.status    = "running"
        self._resume.set()

    def skip_step(self):
        self._skip  = True
        self._redo  = False
        self.status = "running"
        self._resume.set()

    def wait_for_resume(self):
        """Block until user clicks Continue / Redo / Skip"""
        self._resume.wait()

    def take_feedback(self):
        f = self._feedback
        self._feedback = ""
        return f

    def should_redo(self):
        r = self._redo
        self._redo = False
        return r

    def should_skip(self):
        s = self._skip
        self._skip = False
        return s


# Global registry of active sessions
_sessions: dict[str, PipelineSession] = {}


def get_session(run_id: str) -> PipelineSession | None:
    return _sessions.get(run_id)


def new_session(run_id: str) -> PipelineSession:
    s = PipelineSession(run_id)
    _sessions[run_id] = s
    return s


def run_pipeline(session: PipelineSession, idea: str, model_manager,
                 model_overrides: dict = None):
    """
    Generator — yields event dicts.
    Pauses after each step until session.resume() is called.
    Designed to run in a background thread while Flask streams SSE.
    """
    model_overrides = model_overrides or {}
    session.status  = "running"

    router = RouterAgent(model_manager)

    # ── Router: create plan ─────────────────────────────────────────────────
    yield {"type": "agent_start", "agent": "router", "name": "Router",
           "icon": "🧭", "step": 0, "message": "Analysing your idea..."}

    plan   = _get_plan(router, idea, model_overrides.get("router"))
    session.plan = plan

    if not plan:
        yield {"type": "error", "content": "Could not create a plan. Try rephrasing."}
        session.status = "error"; return

    yield {"type": "plan_ready", "plan": plan}

    steps = plan.get("steps", [])
    session.steps   = steps
    session.current = 0

    # ── Run each step ───────────────────────────────────────────────────────
    while session.current < len(steps):
        step      = steps[session.current]
        role      = step.get("agent", "general")
        task      = step.get("task", "")
        step_id   = step.get("id", session.current + 1)
        AgentCls  = AGENT_REGISTRY.get(role, AGENT_REGISTRY["general"])
        agent     = AgentCls(model_manager)
        model     = model_overrides.get(role)
        feedback  = session.take_feedback()

        yield {
            "type": "agent_start", "agent": role, "name": agent.name,
            "icon": agent.icon, "step": step_id,
            "total_steps": len(steps),
            "message": (f"[Redo with feedback] " if feedback else "") +
                       (task[:80] + "..." if len(task) > 80 else task)
        }

        context_str = "\n\n".join(session.context)
        step_output = ""

        for chunk in agent.run(task, context=context_str, model=model, feedback=feedback):
            chunk["step"] = step_id
            chunk["agent"] = role
            yield chunk
            if chunk["type"] == "text":
                step_output += chunk["content"]

        yield {"type": "agent_done", "agent": role, "step": step_id,
               "name": agent.name, "icon": agent.icon}

        # ── PAUSE — wait for user input ─────────────────────────────────────
        yield {"type": "step_pause", "step": step_id, "agent": role,
               "name": agent.name, "icon": agent.icon,
               "message": "Step complete. Continue, give feedback, or skip?"}

        session.pause()
        session.wait_for_resume()  # blocks here until UI sends /continue

        if session.should_skip():
            # User skipped — move on without adding context
            yield {"type": "step_skipped", "step": step_id}
            session.current += 1
            continue

        if session.should_redo():
            # User gave feedback — redo same step (don't advance index)
            yield {"type": "step_redo", "step": step_id, "feedback": session._feedback}
            continue

        # Normal continue — save context and advance
        session.context.append(
            f"[{agent.name} step {step_id}]:\n{step_output[:2000]}"
        )
        session.current += 1

    session.status = "done"
    yield {"type": "pipeline_done", "title": plan.get("title", "Complete")}


def _get_plan(router, idea, model=None):
    full = ""
    for chunk in router.run(idea, model=model):
        if chunk["type"] == "text":
            full += chunk["content"]

    for pattern in [r"```json\s*(.*?)\s*```", r"\{.*\}"]:
        m = re.search(pattern, full, re.DOTALL)
        if m:
            try: return json.loads(m.group(1) if "```" in pattern else m.group(0))
            except: pass

    return {
        "title": idea[:50],
        "summary": idea,
        "steps": [
            {"id":1,"agent":"logic",    "task":f"Plan and design: {idea}"},
            {"id":2,"agent":"coder",    "task":f"Implement fully: {idea}. Read PLAN.md first. Write COMPLETE code."},
            {"id":3,"agent":"reviewer", "task":"Review code, fix bugs, verify it runs correctly."}
        ]
    }
