from fastapi import FastAPI
from .db import init_db
from .oauth import router
from .mcp_server import mcp

app = FastAPI(title="ClassroomGPT", version="0.1.0")
app.include_router(router)

@app.on_event("startup")
def startup():
    init_db()

@app.get("/health")
def health():
    return {"status": "ok", "service": "classroomgpt"}

app.mount("/mcp", mcp.streamable_http_app())
