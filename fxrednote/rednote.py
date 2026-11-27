import json
import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit

import httpx

# rednote serves the whole note to mobile browsers without login; desktop browsers get a login wall
MOBILE_USER_AGENT = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1"
)
STATE_PATTERN = re.compile(r"window\.__INITIAL_STATE__=(.*?)</script>", re.DOTALL)
# The state is a JS object literal, not JSON: missing values are written as a bare `undefined`
UNDEFINED_PATTERN = re.compile(r"(?<=[:\[,])undefined(?=[,}\]])")
NOTE_PATH_PATTERN = re.compile(r"^/(?:explore|discovery/item)/([0-9a-f]{24})/?$")
# Topics are stored as "#name[话题]#" in the description
TOPIC_PATTERN = re.compile(r"#([^#\[\]]+)\[话题\]#")
# Authors separate paragraphs with lines holding only a tab
BLANK_LINES_PATTERN = re.compile(r"\n[ \t]*(?:\n[ \t]*)+")
# Signed image URLs in the page expire (403 after a while), this one doesn't. Originals can be
# HEIC, and imageView2 serves some JPEGs as application/octet-stream, imageMogr2 doesn't.
IMAGE_URL = "https://sns-img-qc.xhscdn.com/{file_id}?imageMogr2/thumbnail/1080x/format/jpg"


class NoteNotFoundError(Exception):
    pass


@dataclass(frozen=True, slots=True)
class Video:
    url: str
    width: int
    height: int


@dataclass(frozen=True, slots=True)
class Note:
    id: str
    title: str
    description: str
    author: str
    author_id: str
    author_avatar: str
    images: list[str]
    video: Video | None
    likes: str
    collects: str
    comments: str
    shares: str
    # Unix seconds
    time: int


def https(url: str) -> str:
    return "https://" + url.removeprefix("http://").removeprefix("https://").removeprefix("//")


def parse_note_url(url: str) -> tuple[str, str] | None:
    """The note ID and xsec_token of a note link, None for anything else"""
    parts = urlsplit(url)
    match = NOTE_PATH_PATTERN.match(parts.path)
    token = parse_qs(parts.query).get("xsec_token")
    if match is None or not token:
        return None
    return match.group(1), token[0]


async def resolve_short_link(client: httpx.AsyncClient, path: str) -> str | None:
    response = await client.get(f"https://xhslink.com{path}", follow_redirects=False)
    return response.headers.get("Location")


async def fetch_note(client: httpx.AsyncClient, note_id: str, xsec_token: str) -> Note:
    response = await client.get(
        f"https://www.xiaohongshu.com/discovery/item/{note_id}",
        params={"xsec_token": xsec_token},
        follow_redirects=True,
    )
    match = STATE_PATTERN.search(response.text)
    if match is None:
        raise NoteNotFoundError(note_id)

    state = json.loads(UNDEFINED_PATTERN.sub("null", match.group(1)))
    data = ((state.get("noteData") or {}).get("data") or {}).get("noteData")
    if not data:
        raise NoteNotFoundError(note_id)
    return parse_note(data)


def parse_note(data: dict) -> Note:
    interact = data.get("interactInfo") or {}
    user = data.get("user") or {}
    description = TOPIC_PATTERN.sub(r"#\1", data.get("desc") or "")
    return Note(
        id=data["noteId"],
        title=data.get("title") or "",
        description=BLANK_LINES_PATTERN.sub("\n\n", description).strip(),
        author=user.get("nickName") or "",
        author_id=user.get("userId") or "",
        author_avatar=https(user["avatar"]) if user.get("avatar") else "",
        images=[image_url(image) for image in data.get("imageList") or []],
        video=parse_video(data.get("video")),
        likes=interact.get("likedCount") or "0",
        collects=interact.get("collectedCount") or "0",
        comments=interact.get("commentCount") or "0",
        shares=interact.get("shareCount") or "0",
        time=int(data.get("time") or 0) // 1000,
    )


def image_url(image: dict) -> str:
    if image.get("fileId"):
        return IMAGE_URL.format(file_id=image["fileId"])
    return https(image["url"])


def parse_video(data: dict | None) -> Video | None:
    streams = ((data or {}).get("media") or {}).get("stream", {}).get("h264") or []
    streams = [stream for stream in streams if stream.get("masterUrl")]
    if not streams:
        return None
    best = max(streams, key=lambda stream: int(stream.get("videoBitrate") or 0))
    return Video(url=https(best["masterUrl"]), width=best["width"], height=best["height"])
