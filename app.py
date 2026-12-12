import os, json, time, uuid, threading
from flask import Flask, render_template, request, jsonify, Response, stream_with_context
from flask_cors import CORS
from dotenv import load_dotenv
load_dotenv()

from model_manager import ModelManager
from pipeline import new_session, get_session, run_pipeline
from agents.specialists import GeneralAgent, AGENT_REGISTRY

app  = Flask(__name__)
CORS(app)
mm   = ModelManager()

DATA_DIR      = "data"
CHATS_FILE    = os.path.join(DATA_DIR, "chats.json")
PROJECTS_FILE = os.path.join(DATA_DIR, "projects.json")
os.makedirs(DATA_DIR,    exist_ok=True)
os.makedirs("workspace", exist_ok=True)

# Active pipeline queues: run_id → list of pending events
_pipeline_queues: dict[str, list] = {}
_pipeline_locks:  dict[str, threading.Lock] = {}
_pipeline_done:   dict[str, threading.Event] = {}


def load_json(path, default):
    if os.path.exists(path):
        try:
            with open(path) as f: return json.load(f)
        except: pass
    return default

def save_json(path, data):
    with open(path,"w") as f: json.dump(data, f, indent=2)


# ── UI ───────────────────────────────────────────────────────────────────────
@app.route("/")
def index(): return render_template("index.html")

@app.route("/api/models")
def get_models(): return jsonify(mm.list_available())

@app.route("/api/roles")
def get_roles():
    from model_manager import ROLE_MODELS
    return jsonify({r:{"selected": mm.best_model_for_role(r)} for r in ROLE_MODELS})


# ── Unified Chat ─────────────────────────────────────────────────────────────
# Smart router: if model thinks user wants to build → asks confirmation
# If user says "go" / "build it" / "yes" with a pipeline_id → launches pipeline

BUILD_TRIGGERS = ["build it","go ahead","start building","yes build","let's build",
                  "do it","proceed","start","go","yes","yep","sure","ok build"]

@app.route("/api/chat", methods=["POST"])
def chat():
    data       = request.json
    message    = data.get("message","")
    chat_id    = data.get("chat_id")
    role       = data.get("role","general")
    model      = data.get("model")
    history    = data.get("history",[])
    pending_idea = data.get("pending_idea","")  # idea waiting for confirmation

    if chat_id:
        chats = load_json(CHATS_FILE,[])
        c = next((c for c in chats if c["id"]==chat_id), None)
        if c:
            history      = c.get("history",[])
            role         = c.get("role", role)
            model        = model or c.get("model")
            pending_idea = c.get("pending_idea","")

    # Check if user is confirming a pending build
    msg_lower = message.lower().strip()
    if pending_idea and any(t in msg_lower for t in BUILD_TRIGGERS):
        # Clear pending idea and launch pipeline
        if chat_id:
            chats = load_json(CHATS_FILE,[])
            for c in chats:
                if c["id"]==chat_id:
                    c["pending_idea"] = ""
                    break
            save_json(CHATS_FILE, chats)

        def launch_pipeline():
            yield f"data: {json.dumps({'type':'text','content':'Starting pipeline now...'})}\n\n"
            yield f"data: {json.dumps({'type':'launch_pipeline','idea':pending_idea})}\n\n"
            yield "data: [DONE]\n\n"
        return Response(stream_with_context(launch_pipeline()), mimetype="text/event-stream",
            headers={"Cache-Control":"no-cache","X-Accel-Buffering":"no","Connection":"keep-alive"})

    # Normal chat
    AgentCls = AGENT_REGISTRY.get(role, GeneralAgent)
    agent    = AgentCls(mm)
    if model: mm._loaded_model = None

    def generate():
        last_ping  = time.time()
        full_reply = ""
        context    = "\n".join(
            f"{'User' if m['role']=='user' else 'Agent'}: {m['content']}"
            for m in history[-10:]
        )

        # Check if message sounds like building something new
        wants_to_build = _detect_build_intent(message, history)

        if wants_to_build and not pending_idea:
            # Ask for confirmation before launching pipeline
            confirm_msg = (f"That sounds like something I should build for you!\n\n"
                          f"Here's what I'll do:\n**Idea:** {message}\n\n"
                          f"I'll plan it, design it, write all the code, and review it using specialist agents.\n\n"
                          f"Type **'build it'** or **'go ahead'** to start the pipeline, or keep chatting to refine the idea first.")
            # Save pending idea to chat
            if chat_id:
                chats = load_json(CHATS_FILE,[])
                for c in chats:
                    if c["id"]==chat_id:
                        c["pending_idea"] = message
                        break
                save_json(CHATS_FILE, chats)

            yield f"data: {json.dumps({'type':'text','content':confirm_msg,'suggest_pipeline':True,'idea':message})}\n\n"
            yield "data: [DONE]\n\n"
            return

        for chunk in agent.run(message, context=context, model=model):
            yield f"data: {json.dumps(chunk)}\n\n"
            if chunk["type"]=="text": full_reply+=chunk["content"]
            if time.time()-last_ping>15: yield ": keepalive\n\n"; last_ping=time.time()

        if chat_id:
            chats = load_json(CHATS_FILE,[])
            for c in chats:
                if c["id"]==chat_id:
                    c.setdefault("history",[])
                    c["history"].append({"role":"user","content":message})
                    c["history"].append({"role":"assistant","content":full_reply})
                    c["history"] = c["history"][-40:]
                    c["updated"] = time.time()
                    if len(c["history"])==2 and c["name"]=="New Chat":
                        c["name"] = message[:42]+("…" if len(message)>42 else "")
                    break
            save_json(CHATS_FILE, chats)

        yield "data: [DONE]\n\n"

    return Response(stream_with_context(generate()), mimetype="text/event-stream",
        headers={"Cache-Control":"no-cache","X-Accel-Buffering":"no",
                 "Connection":"keep-alive","Transfer-Encoding":"chunked"})


def _detect_build_intent(message: str, history: list) -> bool:
    """Simple heuristic: does this message sound like wanting to build something?"""
    m = message.lower()
    build_words = ["build","create","make","develop","code","write a","implement",
                   "i want","i need","can you build","generate a","design a"]
    project_words = ["app","website","tool","script","api","dashboard","system",
                     "tracker","bot","game","cli","program","project"]
    has_build  = any(w in m for w in build_words)
    has_project = any(w in m for w in project_words)
    # Only suggest pipeline if no recent pipeline offer in history
    recent = " ".join(h.get("content","") for h in history[-3:])
    already_offered = "build it" in recent or "pipeline" in recent
    return has_build and has_project and not already_offered and len(message) > 20


# ── Pipeline: start ──────────────────────────────────────────────────────────
@app.route("/api/pipeline/start", methods=["POST"])
def pipeline_start():
    data   = request.json
    idea   = data.get("idea","")
    run_id = "run-" + str(uuid.uuid4())[:8]

    session = new_session(run_id)
    queue   = []
    lock    = threading.Lock()
    done    = threading.Event()
    _pipeline_queues[run_id] = queue
    _pipeline_locks[run_id]  = lock
    _pipeline_done[run_id]   = done

    def pipeline_thread():
        for event in run_pipeline(session, idea, mm, data.get("model_overrides",{})):
            with lock: queue.append(event)
        done.set()

    t = threading.Thread(target=pipeline_thread, daemon=True)
    t.start()

    return jsonify({"run_id": run_id})


# ── Pipeline: SSE stream ──────────────────────────────────────────────────────
@app.route("/api/pipeline/stream/<run_id>")
def pipeline_stream(run_id):
    queue = _pipeline_queues.get(run_id, [])
    lock  = _pipeline_locks.get(run_id, threading.Lock())
    done  = _pipeline_done.get(run_id, threading.Event())

    def generate():
        sent = 0
        while True:
            with lock:
                while sent < len(queue):
                    yield f"data: {json.dumps(queue[sent])}\n\n"
                    sent += 1
            if done.is_set() and sent >= len(queue):
                break
            time.sleep(0.05)
            yield ": keepalive\n\n"
        yield "data: [DONE]\n\n"

    return Response(stream_with_context(generate()), mimetype="text/event-stream",
        headers={"Cache-Control":"no-cache","X-Accel-Buffering":"no","Connection":"keep-alive"})


# ── Pipeline: continue / feedback / skip ─────────────────────────────────────
@app.route("/api/pipeline/continue", methods=["POST"])
def pipeline_continue():
    data     = request.json
    run_id   = data.get("run_id")
    feedback = data.get("feedback","")
    action   = data.get("action","continue")  # continue / skip / redo

    session = get_session(run_id)
    if not session: return jsonify({"error":"Session not found"}),404

    if action == "skip":
        session.skip_step()
    elif action == "redo" and feedback:
        session._feedback = feedback
        session._redo     = True
        session.status    = "running"
        session._resume.set()
    else:
        session.resume(feedback)

    return jsonify({"ok":True,"status":session.status})


@app.route("/api/pipeline/status/<run_id>")
def pipeline_status(run_id):
    session = get_session(run_id)
    if not session: return jsonify({"error":"Not found"}),404
    return jsonify({"status":session.status,"step":session.current,"steps":len(session.steps)})


# ── Workspace ─────────────────────────────────────────────────────────────────
@app.route("/api/workspace")
def get_workspace():
    files=[]
    for root, dirs, fs in os.walk("workspace"):
        dirs[:] = [d for d in dirs if not d.startswith(".")]
        for f in fs:
            full = os.path.join(root,f)
            rel  = os.path.relpath(full,"workspace")
            files.append({"name":rel,"size":os.path.getsize(full),
                          "ext": os.path.splitext(f)[1].lower()})
    return jsonify(files)

@app.route("/api/workspace/read", methods=["POST"])
def read_ws_file():
    path = os.path.join("workspace", request.json.get("filename",""))
    if os.path.exists(path) and os.path.isfile(path):
        with open(path,"r",errors="replace") as f: return jsonify({"content":f.read()})
    return jsonify({"error":"Not found"}),404

@app.route("/api/workspace/write", methods=["POST"])
def write_ws_file():
    filename = request.json.get("filename","")
    content  = request.json.get("content","")
    path = os.path.join("workspace", filename)
    os.makedirs(os.path.dirname(path),exist_ok=True)
    with open(path,"w",encoding="utf-8") as f: f.write(content)
    return jsonify({"ok":True})

@app.route("/api/workspace/patch", methods=["POST"])
def patch_ws_file():
    """Apply agent correction to a specific file"""
    filename = request.json.get("filename","")
    instruction = request.json.get("instruction","")
    run_id   = request.json.get("run_id","")

    agent = AGENT_REGISTRY["coder"](mm)
    task  = f"Read the file '{filename}', then apply this correction: {instruction}\nWrite the corrected file back using write_file."
    result_text = ""

    def generate():
        nonlocal result_text
        for chunk in agent.run(task):
            yield f"data: {json.dumps(chunk)}\n\n"
            if chunk["type"]=="text": result_text+=chunk["content"]
        yield "data: [DONE]\n\n"

    return Response(stream_with_context(generate()), mimetype="text/event-stream",
        headers={"Cache-Control":"no-cache","X-Accel-Buffering":"no","Connection":"keep-alive"})


# ── Chats ─────────────────────────────────────────────────────────────────────
@app.route("/api/chats", methods=["GET"])
def list_chats(): return jsonify(load_json(CHATS_FILE,[]))

@app.route("/api/chats", methods=["POST"])
def create_chat():
    chats=load_json(CHATS_FILE,[])
    c={"id":str(uuid.uuid4())[:8],"name":request.json.get("name","New Chat"),
       "role":request.json.get("role","general"),"model":request.json.get("model"),
       "history":[],"pending_idea":"","created":time.time(),"updated":time.time()}
    chats.append(c); save_json(CHATS_FILE,chats)
    return jsonify(c)

@app.route("/api/chats/<cid>", methods=["GET"])
def get_chat(cid):
    c=next((c for c in load_json(CHATS_FILE,[]) if c["id"]==cid),None)
    return jsonify(c) if c else (jsonify({"error":"Not found"}),404)

@app.route("/api/chats/<cid>", methods=["PUT"])
def update_chat(cid):
    chats=load_json(CHATS_FILE,[])
    for c in chats:
        if c["id"]==cid:
            for k in ["name","role","model","pending_idea"]:
                if k in request.json: c[k]=request.json[k]
            c["updated"]=time.time(); break
    save_json(CHATS_FILE,chats)
    return jsonify({"ok":True})

@app.route("/api/chats/<cid>", methods=["DELETE"])
def delete_chat(cid):
    save_json(CHATS_FILE,[c for c in load_json(CHATS_FILE,[]) if c["id"]!=cid])
    return jsonify({"ok":True})


# ── Projects ──────────────────────────────────────────────────────────────────
@app.route("/api/projects", methods=["GET"])
def list_projects(): return jsonify(load_json(PROJECTS_FILE,[]))

@app.route("/api/projects", methods=["POST"])
def create_project():
    projects=load_json(PROJECTS_FILE,[])
    p={"id":str(uuid.uuid4())[:8],"name":request.json.get("name","Project"),
       "color":request.json.get("color","#6c5ce7"),"created":time.time()}
    projects.append(p); save_json(PROJECTS_FILE,projects)
    return jsonify(p)

@app.route("/api/projects/<pid>", methods=["DELETE"])
def delete_project(pid):
    save_json(PROJECTS_FILE,[p for p in load_json(PROJECTS_FILE,[]) if p["id"]!=pid])
    return jsonify({"ok":True})


if __name__=="__main__":
    print("\n⚡ AgentOS v5 → http://localhost:5000\n")
    app.run(debug=True, host="0.0.0.0", port=5000, threaded=True)
