import base64
import time
import uuid
from typing import Any, Dict, List

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from pydantic import BaseModel

app = FastAPI(title="Google Chromen Bridge")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

PENDING_COMMANDS: List[Dict[str, Any]] = []
COMMAND_RESULTS: Dict[str, Dict[str, Any]] = {}
LATEST_FRAME: Dict[str, Any] = {
    "jpeg_b64": "",
    "updated_at": 0.0,
    "pc_label": "PC",
}
PC_HEARTBEAT: Dict[str, Any] = {
    "pc_label": "PC",
    "last_seen": 0.0,
}


class CommandRequest(BaseModel):
    action: str
    params: Dict[str, Any] = {}


class AgentPollRequest(BaseModel):
    pc_label: str = "PC"


class AgentResultRequest(BaseModel):
    cmd_id: str
    ok: bool = True
    message: str = ""
    pc_label: str = "PC"


class AgentFrameRequest(BaseModel):
    pc_label: str = "PC"
    jpeg_b64: str


@app.get("/health")
def health():
    now = time.time()
    last_seen = float(PC_HEARTBEAT.get("last_seen", 0.0))
    pc_online = last_seen > 0 and (now - last_seen) <= 15.0
    return {
        "ok": True,
        "pc_online": pc_online,
        "pc_label": PC_HEARTBEAT.get("pc_label", "PC"),
        "last_seen_ago": round(now - last_seen, 1) if last_seen > 0 else None,
        "frame_age": round(now - float(LATEST_FRAME.get("updated_at", 0.0)), 1)
        if LATEST_FRAME.get("updated_at")
        else None,
    }


@app.post("/cmd")
def push_command(req: CommandRequest):
    cmd_id = str(uuid.uuid4())
    item = {
        "id": cmd_id,
        "action": req.action.strip(),
        "params": req.params or {},
        "created_at": time.time(),
    }
    PENDING_COMMANDS.append(item)

    deadline = time.time() + 4.0
    while time.time() < deadline:
        if cmd_id in COMMAND_RESULTS:
            res = COMMAND_RESULTS.pop(cmd_id)
            return {
                "ok": res.get("ok", True),
                "cmd_id": cmd_id,
                "message": res.get("message", "OK"),
            }
        time.sleep(0.1)

    return {
        "ok": True,
        "cmd_id": cmd_id,
        "message": f"Queued: {req.action}",
    }


@app.post("/agent/poll")
def agent_poll(req: AgentPollRequest):
    PC_HEARTBEAT["pc_label"] = req.pc_label or "PC"
    PC_HEARTBEAT["last_seen"] = time.time()
    batch = list(PENDING_COMMANDS)
    PENDING_COMMANDS.clear()
    return {"ok": True, "commands": batch}


@app.post("/agent/result")
def agent_result(req: AgentResultRequest):
    PC_HEARTBEAT["pc_label"] = req.pc_label or PC_HEARTBEAT.get("pc_label", "PC")
    PC_HEARTBEAT["last_seen"] = time.time()
    COMMAND_RESULTS[req.cmd_id] = {
        "ok": req.ok,
        "message": req.message,
        "ts": time.time(),
    }
    return {"ok": True}


@app.post("/agent/frame")
def agent_frame(req: AgentFrameRequest):
    PC_HEARTBEAT["pc_label"] = req.pc_label or PC_HEARTBEAT.get("pc_label", "PC")
    PC_HEARTBEAT["last_seen"] = time.time()
    LATEST_FRAME["jpeg_b64"] = req.jpeg_b64
    LATEST_FRAME["pc_label"] = req.pc_label or "PC"
    LATEST_FRAME["updated_at"] = time.time()
    return {"ok": True}


@app.get("/frame")
def get_frame():
    if not LATEST_FRAME.get("jpeg_b64"):
        raise HTTPException(status_code=404, detail="No frame yet")
    try:
        raw_bytes = base64.b64decode(LATEST_FRAME["jpeg_b64"])
    except Exception:
        raise HTTPException(status_code=500, detail="Bad frame data")
    return Response(
        content=raw_bytes,
        media_type="image/jpeg",
        headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
    )
