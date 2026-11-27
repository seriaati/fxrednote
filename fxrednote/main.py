import logging
import re
from contextlib import asynccontextmanager

import httpx
from cachetools import TTLCache
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from . import rednote
from .embed import note_to_html
from .rednote import Note

GITHUB_LINK = "https://github.com/seriaati/fxrednote"
# Short link types seen so far are single letters: xhslink.com/o/..., /a/..., /m/...
SHORT_LINK_TYPE = re.compile(r"[a-z]")

log = logging.getLogger("uvicorn.error")
# Image URLs in a note are signed with a timestamp and their lifetime is unknown, so keep notes briefly
notes = TTLCache[str, Note](maxsize=10_000, ttl=60 * 60)
short_links = TTLCache[str, str](maxsize=10_000, ttl=24 * 60 * 60)
client: httpx.AsyncClient


@asynccontextmanager
async def lifespan(_: FastAPI):
    global client
    client = httpx.AsyncClient(headers={"User-Agent": rednote.MOBILE_USER_AGENT}, timeout=5)
    yield
    await client.aclose()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


def is_bot(request: Request) -> bool:
    user_agent = request.headers.get("User-Agent", "").lower()
    return "bot" in user_agent


def with_query(url: str, request: Request) -> str:
    return f"{url}?{request.url.query}" if request.url.query else url


async def embed_note(note_id: str, xsec_token: str, original_url: str) -> Response:
    note = notes.get(note_id)
    if note is None:
        try:
            note = notes[note_id] = await rednote.fetch_note(client, note_id, xsec_token)
        except rednote.NoteNotFoundError:
            log.info("Note %s not found, deleted or bad xsec_token", note_id)
            return RedirectResponse(original_url)
        except Exception:
            # rednote's own preview is better than none
            log.exception("Failed to fetch note %s", note_id)
            return RedirectResponse(original_url)
    return HTMLResponse(note_to_html(note, original_url))


@app.get("/")
async def index() -> Response:
    return RedirectResponse(GITHUB_LINK)


@app.get("/robots.txt")
async def robots() -> Response:
    return Response("User-agent: *\nDisallow: /", media_type="text/plain")


@app.get("/explore/{note_id}")
@app.get("/discovery/item/{note_id}")
async def note(request: Request, note_id: str, xsec_token: str | None = None) -> Response:
    original_url = with_query(f"https://www.xiaohongshu.com{request.url.path}", request)
    if not is_bot(request) or not xsec_token:
        return RedirectResponse(original_url)
    return await embed_note(note_id, xsec_token, original_url)


@app.get("/{share_type}/{share_id}")
async def short_link(request: Request, share_type: str, share_id: str) -> Response:
    if not SHORT_LINK_TYPE.fullmatch(share_type):
        return fallback(request)

    path = f"/{share_type}/{share_id}"
    original_url = f"https://xhslink.com{path}"
    if not is_bot(request):
        return RedirectResponse(original_url)

    location = short_links.get(path)
    if location is None:
        try:
            location = await rednote.resolve_short_link(client, path)
        except httpx.HTTPError:
            log.exception("Failed to resolve short link %s", path)
            return RedirectResponse(original_url)
        if location is None:
            return RedirectResponse(original_url)
        short_links[path] = location

    parsed = rednote.parse_note_url(location)
    if parsed is None:
        return RedirectResponse(original_url)
    return await embed_note(*parsed, original_url)


@app.api_route("/{path:path}", methods=["GET", "HEAD"])
def fallback(request: Request) -> Response:
    return RedirectResponse(with_query(f"https://www.xiaohongshu.com{request.url.path}", request))
