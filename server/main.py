"""Web application: pages, search, video details and HLS streaming."""

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI, Query, Request
from fastapi import Path as PathParam
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import hls
from .auth import (
    COOKIE_NAME,
    SESSION_LIFETIME,
    LoginLimiter,
    PasswordStore,
    Sessions,
    is_allowed_host,
    is_local_address,
)
from .links import LinkError, parse_input
from .media import Media
from .youtube import Catalog, Search, YouTubeError

WEB = Path(__file__).resolve().parent.parent / "web"
PLAYLIST_TYPE = "application/vnd.apple.mpegurl"
PUBLIC_PATHS = {
    "/login",
    "/api/login",
    "/static/style.css",
    "/static/theme.js",
    "/static/login.js",
    "/static/icon.svg",
}
SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; img-src 'self' https://i.ytimg.com; media-src 'self' blob:; "
        "worker-src 'self' blob:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    ),
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
}

VideoId = PathParam(pattern=r"^[A-Za-z0-9_-]{11}$")
Itag = PathParam(pattern=r"^[A-Za-z0-9_-]{1,40}$")


class Login(BaseModel):
    password: str = Field(max_length=200)


def create_app(passwords: PasswordStore | None = None) -> FastAPI:
    """Create the app. Passing "passwords" turns on local network mode."""
    lan = passwords is not None
    sessions = Sessions()
    limiter = LoginLimiter()
    catalog = Catalog()
    search = Search()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        async with httpx.AsyncClient(timeout=httpx.Timeout(20, connect=10), follow_redirects=True) as client:
            app.state.media = Media(catalog, client)
            yield

    app = FastAPI(title="YourTube", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def protect(request: Request, call_next):
        address = request.client.host if request.client else ""
        path = request.url.path
        if not is_local_address(address) or not is_allowed_host(request.headers.get("host", ""), lan):
            response = JSONResponse({"error": "Not allowed."}, 403)
        elif lan and path not in PUBLIC_PATHS and not sessions.is_valid(request.cookies.get(COOKIE_NAME)):
            if path in ("/", "/watch"):
                response = RedirectResponse("/login", 303)
            else:
                response = JSONResponse({"error": "Sign in first."}, 401)
        else:
            response = await call_next(request)
        response.headers.update(SECURITY_HEADERS)
        # "no-store" keeps browsers from writing pieces of video to their disk cache.
        response.headers["Cache-Control"] = "no-cache" if path.startswith("/static/") else "no-store"
        return response

    @app.exception_handler(YouTubeError)
    async def youtube_error(_request: Request, error: YouTubeError):
        return JSONResponse({"error": str(error)}, 502)

    @app.exception_handler(KeyError)
    async def not_found(_request: Request, _error: KeyError):
        return JSONResponse({"error": "Not found."}, 404)

    @app.get("/")
    @app.get("/watch")
    async def page():
        return FileResponse(WEB / "index.html")

    @app.get("/login")
    async def login_page():
        return FileResponse(WEB / "login.html") if lan else RedirectResponse("/", 303)

    @app.post("/api/login")
    async def login(body: Login, request: Request):
        if not lan:
            return JSONResponse({"error": "No password is needed."}, 404)
        address = request.client.host
        if limiter.is_locked(address):
            return JSONResponse({"error": "Too many attempts. Wait a minute and try again."}, 429)
        limiter.attempt(address)
        if not await asyncio.to_thread(passwords.matches, body.password):
            return JSONResponse({"error": "Wrong password."}, 401)
        limiter.succeed(address)
        response = JSONResponse({"ok": True})
        response.set_cookie(
            COOKIE_NAME, sessions.create(), max_age=SESSION_LIFETIME, httponly=True, samesite="strict"
        )
        return response

    @app.get("/api/open")
    async def open_input(text: str = Query(min_length=1, max_length=2000)):
        try:
            return parse_input(text)
        except LinkError as error:
            return JSONResponse({"error": str(error)}, 400)

    @app.get("/api/search")
    async def search_videos(q: str = Query(min_length=1, max_length=200), offset: int = Query(0, ge=0, le=480)):
        return await search.page(q, offset)

    @app.get("/api/video/{video_id}")
    async def video_details(video_id: str = VideoId):
        return (await catalog.get(video_id)).details

    @app.get("/stream/{video_id}/master.m3u8")
    async def master(video_id: str = VideoId):
        video = await catalog.get(video_id)
        return Response(hls.master_playlist(video.videos, video.audio), media_type=PLAYLIST_TYPE)

    @app.get("/stream/{video_id}/{itag}.m3u8")
    async def media_playlist(request: Request, video_id: str = VideoId, itag: str = Itag):
        index = await request.app.state.media.index(video_id, itag)
        return Response(hls.media_playlist(index, itag), media_type=PLAYLIST_TYPE)

    @app.get("/stream/{video_id}/{itag}/init.mp4")
    async def init_segment(request: Request, video_id: str = VideoId, itag: str = Itag):
        return Response(await request.app.state.media.init(video_id, itag), media_type="video/mp4")

    @app.get("/stream/{video_id}/{itag}/{number}.m4s")
    async def segment(request: Request, video_id: str = VideoId, itag: str = Itag, number: int = PathParam(ge=0)):
        return Response(await request.app.state.media.segment(video_id, itag, number), media_type="video/mp4")

    app.mount("/static", StaticFiles(directory=WEB), name="static")
    return app
