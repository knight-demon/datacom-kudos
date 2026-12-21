"""Same-origin web application. Launch with uvicorn kudos.app:app."""

import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import auth, posts
from .db import default_path, init_db

STATIC = Path(__file__).with_name("static")
logger = logging.getLogger("uvicorn.error")
CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)


async def invalid_request(request: Request, exc: RequestValidationError):
    # Framework validation details can echo passwords and private message text.
    first = exc.errors()[0]
    field = first["loc"][-1]
    details = {
        "recipient_id": "Choose a valid colleague.",
        "message": "Enter a message of 1 to 500 characters.",
        "reason": "Enter a private reason of 1 to 200 characters.",
        "badge": "Choose a valid sticker.",
        "scope": "Select a valid feed.",
        "before": "Use a positive post ID to load older kudos.",
    }
    detail = details.get(field, "Check the submitted fields and try again.")
    return JSONResponse({"detail": detail}, status_code=422)


async def security(request: Request, call_next):
    write = request.method in {"POST", "PUT", "PATCH", "DELETE"}
    feed = request.method == "GET" and request.url.path == "/api/kudos"
    api = request.url.path.startswith("/api/")
    try:
        if write and request.headers.get("X-Kudos-Request") != "1":
            response = JSONResponse({"detail": "Missing request header."}, status_code=403)
        elif api and request.query_params and (
            not feed or len(request.query_params.multi_items()) != len(request.query_params)
        ):
            response = JSONResponse({"detail": "Unexpected query fields."}, status_code=422)
        else:
            response = await call_next(request)
    except Exception as error:
        logger.error("Request failed (%s)", type(error).__name__)
        response = JSONResponse(
            {"detail": "Unable to complete the request. Please try again."}, status_code=500
        )
    if api:
        response.headers["Cache-Control"] = "no-store"
    response.headers["Content-Security-Policy"] = CSP
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    return response


def create_app(db_path=None, demo=None, secure=None) -> FastAPI:
    demo = os.getenv("KUDOS_DEMO") == "1" if demo is None else demo
    secure = os.getenv("KUDOS_SECURE") == "1" if secure is None else secure
    path = default_path(demo) if db_path is None else Path(db_path)
    if db_path is not None:
        init_db(path, demo)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # Importing the factory for tests or tooling must not touch real data.
        if db_path is None:
            init_db(path, demo)
        yield

    app = FastAPI(lifespan=lifespan, openapi_url=None)
    app.state.db_path = path
    app.state.demo = demo
    app.state.secure = secure
    app.middleware("http")(security)
    app.add_exception_handler(RequestValidationError, invalid_request)
    app.include_router(auth.router)
    app.include_router(posts.router)

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


app = create_app()
