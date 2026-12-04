"""FastAPI entry point and static interface."""
from contextlib import asynccontextmanager
from pathlib import Path
import os

from fastapi import FastAPI, Request, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .db import database
from .routes import router, LoginLimiter

FRONTEND = Path(__file__).resolve().parents[1] / "frontend"


class RequestGuard:
    """Bound request bodies before JSON parsing; throttle API traffic per peer."""
    MAX_BODY = 64 * 1024

    def __init__(self, app):
        self.app = app
        self.limiter = LoginLimiter(limit=600, window=60)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope["path"].startswith("/api/"):
            return await self.app(scope, receive, send)
        async def reject(status, message, headers=None):
            response = JSONResponse({"detail": message}, status_code=status, headers=headers)
            await response(scope, receive, send)
        try:
            self.limiter.check((scope.get("client") or ("local", 0))[0])
        except HTTPException as exc:
            return await reject(exc.status_code, exc.detail, exc.headers)
        if scope["method"] not in ("POST", "PATCH", "PUT", "DELETE"):
            return await self.app(scope, receive, send)
        chunks = bytearray()
        headers = dict(scope.get("headers", []))
        if b"content-length" in headers:
            try:
                length = int(headers[b"content-length"])
                if length < 0:
                    raise ValueError()
            except ValueError:
                return await reject(400, "Tamanho da requisição inválido.")
            if length > self.MAX_BODY:
                return await reject(413, "Requisição muito grande.")
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            data = message.get("body", b"")
            if len(chunks) + len(data) > self.MAX_BODY:
                return await reject(413, "Requisição muito grande.")
            chunks.extend(data)
            if not message.get("more_body", False):
                break
        delivered = False

        async def replay():
            nonlocal delivered
            if not delivered:
                delivered = True
                return {"type": "http.request", "body": bytes(chunks), "more_body": False}
            return await receive()

        return await self.app(scope, replay, send)


def create_app(db_path=None, *, enable_docs=None):
    @asynccontextmanager
    async def lifespan(app):
        engine, app.state.sessions = database(db_path)
        app.state.limiter = LoginLimiter()
        try:
            yield
        finally:
            engine.dispose()

    if enable_docs is None:
        enable_docs = os.getenv("HELPDESK_API_DOCS") == "1"
    app = FastAPI(title="HelpDesk API", version="0.3.1", lifespan=lifespan,
                  docs_url="/docs" if enable_docs else None,
                  redoc_url="/redoc" if enable_docs else None,
                  openapi_url="/openapi.json" if enable_docs else None)
    app.add_middleware(RequestGuard)
    app.include_router(router)

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        return JSONResponse(status_code=422, content={"detail": [
            {"loc": e["loc"], "msg": "Campo inválido."} for e in exc.errors()
        ]})

    @app.middleware("http")
    async def headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        if request.url.path.startswith("/api") or request.url.path == "/":
            response.headers["Cache-Control"] = "no-store"
        if request.url.path == "/":
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; script-src 'self'; style-src 'self'; "
                "img-src 'self' data:; connect-src 'self'; object-src 'none'; "
                "base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
            )
        return response

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(FRONTEND / "index.html")

    app.mount("/assets", StaticFiles(directory=FRONTEND / "assets", check_dir=False), name="assets")
    return app


app = create_app()
