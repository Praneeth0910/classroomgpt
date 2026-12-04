from contextlib import asynccontextmanager

from fastapi import FastAPI
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .config import settings
from .db import init_db
from .mcp_server import mcp
from .oauth import router

streamable_http_app = mcp.streamable_http_app()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    async with mcp.session_manager.run():
        yield


app = FastAPI(title="ClassroomGPT", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=settings.trusted_hosts,
    www_redirect=False,
)
app.include_router(router)


@app.get("/health")
def health():
    return {"status": "ok", "service": "classroomgpt"}


app.mount("/", streamable_http_app)
