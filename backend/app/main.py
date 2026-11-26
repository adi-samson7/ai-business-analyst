import logging

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.agent.llm import LLMClient
from app.api import dashboard, datasets, query
from app.config import get_settings
from app.errors import UserError

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
# httpx logs every request URL at INFO; the app logs its own LLM failures.
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("app")

settings = get_settings()
app = FastAPI(title="AI Business Analyst", version="1.0.0")


@app.middleware("http")
async def guard_requests(request: Request, call_next):
    # Cheap early size check; the upload handler also counts bytes while saving.
    length = request.headers.get("content-length", "")
    limit_mb = get_settings().max_upload_mb
    if length.isdigit() and int(length) > (limit_mb + 1) * 1024 * 1024:
        return JSONResponse({"detail": f"The file is larger than the {limit_mb} MB limit."}, status_code=413)
    try:
        return await call_next(request)
    except Exception:
        # Answered here, inside the CORS layer, so the browser can read the message.
        log.exception("unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse({"detail": "Something went wrong on the server. Please try again."}, status_code=500)


# Added last so it wraps the middleware above and its error responses.
app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip() for origin in settings.cors_origins.split(",") if origin.strip()],
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],
)


@app.exception_handler(UserError)
def handle_user_error(_: Request, exc: UserError) -> JSONResponse:
    return JSONResponse({"detail": exc.message}, status_code=exc.status_code)


for router in (datasets.router, query.router, dashboard.router):
    app.include_router(router)


@app.get("/api/health")
def health() -> dict:
    current = get_settings()
    return {
        "status": "ok",
        "max_upload_mb": current.max_upload_mb,
        "llm": [{"provider": p, "model": m} for p, m in LLMClient(current).providers()],
        "send_sample_data": current.send_sample_data,
    }
