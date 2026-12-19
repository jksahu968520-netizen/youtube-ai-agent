"""FastAPI app: web panel + API + YouTube OAuth callback."""
import json
import os
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import autopilot, config, jobs, youtube

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "app" / "static"

app = FastAPI(title="YouTube AI Agent")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.on_event("startup")
def _startup():
    autopilot.start()

VOICES = [
    {"id": "hi-IN-SwaraNeural", "label": "Hindi - Female (Swara)", "lang": "hindi"},
    {"id": "hi-IN-MadhurNeural", "label": "Hindi - Male (Madhur)", "lang": "hindi"},
    {"id": "en-IN-NeerjaNeural", "label": "English India - Female (Neerja)", "lang": "english"},
    {"id": "en-IN-PrabhatNeural", "label": "English India - Male (Prabhat)", "lang": "english"},
    {"id": "en-US-AriaNeural", "label": "English US - Female (Aria)", "lang": "english"},
    {"id": "en-US-GuyNeural", "label": "English US - Male (Guy)", "lang": "english"},
]
CATEGORIES = [
    {"id": "22", "label": "People & Blogs"},
    {"id": "27", "label": "Education"},
    {"id": "24", "label": "Entertainment"},
    {"id": "28", "label": "Science & Technology"},
    {"id": "23", "label": "Comedy"},
    {"id": "17", "label": "Sports"},
    {"id": "26", "label": "Howto & Style"},
    {"id": "10", "label": "Music"},
    {"id": "20", "label": "Gaming"},
    {"id": "25", "label": "News & Politics"},
]


def _is_local_host(h: str | None) -> bool:
    if not h:
        return True
    h = h.lower()
    return (
        h in ("localhost", "127.0.0.1", "::1", "0.0.0.0")
        or h.startswith("10.") or h.startswith("192.168.") or h.startswith("127.")
        or (h.startswith("172.") and 16 <= int(h.split(".")[1] or 0) <= 31)
    )


def base_url(request: Request) -> str:
    # Behind the preview proxy the Host header is an internal IP, so take the
    # public origin from the browser's Referer when it is available.
    ref = request.headers.get("referer", "")
    if ref:
        from urllib.parse import urlparse
        u = urlparse(ref)
        if u.scheme in ("http", "https") and u.netloc and not _is_local_host(u.hostname):
            return f"{u.scheme}://{u.netloc}".rstrip("/")
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme
    if host.endswith((".agent37.app", ".freebuff.site", ".trycloudflare.com", ".ngrok-free.app")):
        proto = "https"
    return f"{proto}://{host}".rstrip("/")


def redirect_uri_for(request: Request) -> str:
    env = os.environ.get("OAUTH_REDIRECT_URI", "").strip()
    if env:
        return env
    return base_url(request) + "/oauth/callback"


# ------------------------------------------------------------------ pages
@app.get("/", response_class=FileResponse)
def index():
    return FileResponse(str(STATIC_DIR / "index.html"))


@app.get("/api/health")
def health():
    return {"ok": True}


# ------------------------------------------------------------------ config
class ConfigUpdate(BaseModel):
    niche: str | None = None
    language: str | None = None
    voice: str | None = None
    format: str | None = None
    scene_count: int | None = None
    privacy: str | None = None
    category_id: str | None = None
    made_for_kids: bool | None = None
    yt_client_id: str | None = None
    yt_client_secret: str | None = None
    auto_mode: bool | None = None
    auto_upload: bool | None = None
    posts_per_day: int | None = None
    topic_queue: str | None = None


def _config_payload() -> dict:
    s = config.get_settings()
    return {
        "settings": s,
        "voices": VOICES,
        "categories": CATEGORIES,
        "providers": {
            "gemini": bool(os.environ.get("GEMINI_API_KEY", "").strip()),
            "groq": bool(os.environ.get("GROQ_API_KEY", "").strip()),
            "openrouter": bool(os.environ.get("OPENROUTER_API_KEY", "").strip()),
            "kilo": True,
            "ovh": True,
            "pollinations": True,
        },
        "has_client": youtube.has_client(),
    }


@app.get("/api/config")
def get_config():
    return _config_payload()


@app.post("/api/config")
def post_config(upd: ConfigUpdate):
    data = upd.model_dump(exclude_none=True)
    if "language" in data and data["language"] not in ("hindi", "english"):
        data["language"] = "hindi"
    if "format" in data and data["format"] not in ("short", "landscape"):
        data["format"] = "short"
    if "privacy" in data and data["privacy"] not in ("public", "unlisted", "private"):
        data["privacy"] = "public"
    if "scene_count" in data:
        try:
            data["scene_count"] = max(3, min(10, int(data["scene_count"])))
        except Exception:
            data.pop("scene_count")
    if "voice" in data:
        data["voice"] = str(data["voice"]).strip()[:60]
    if "yt_client_id" in data:
        data["yt_client_id"] = str(data["yt_client_id"]).strip()
    if "yt_client_secret" in data:
        data["yt_client_secret"] = str(data["yt_client_secret"]).strip()
    if "posts_per_day" in data:
        try:
            data["posts_per_day"] = max(1, min(5, int(data["posts_per_day"])))
        except Exception:
            data.pop("posts_per_day")
    if "topic_queue" in data:
        data["topic_queue"] = str(data["topic_queue"]).strip()[:1500]
    config.save_settings(data)
    if data.get("auto_mode"):
        autopilot.wake()
    return _config_payload()


# ------------------------------------------------------------------ autopilot
class AutoUpdate(BaseModel):
    auto_mode: bool | None = None
    auto_upload: bool | None = None
    posts_per_day: int | None = None
    topic_queue: str | None = None


@app.get("/api/autopilot")
def get_autopilot():
    return autopilot.status_payload()


@app.post("/api/autopilot")
def post_autopilot(upd: AutoUpdate):
    data = upd.model_dump(exclude_none=True)
    if "posts_per_day" in data:
        try:
            data["posts_per_day"] = max(1, min(5, int(data["posts_per_day"])))
        except Exception:
            data.pop("posts_per_day")
    if "topic_queue" in data:
        data["topic_queue"] = str(data["topic_queue"]).strip()[:1500]
    config.save_settings(data)
    if data.get("auto_mode"):
        autopilot.wake()
    return autopilot.status_payload()


@app.post("/api/autopilot/run-now")
def autopilot_run_now():
    try:
        res = autopilot.run_now()
    except autopilot.AutoError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"message": res.get("message"), "job": res.get("job"), "auto": autopilot.status_payload()}


@app.post("/api/autopilot/sync")
def autopilot_sync():
    res = autopilot.sync_stats(force=True)
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("error") or "Stats refresh fail hue")
    return autopilot.status_payload()


# ------------------------------------------------------------------ youtube
@app.get("/api/youtube/status")
def yt_status(request: Request):
    ru = redirect_uri_for(request)
    out = {
        "connected": youtube.is_connected(),
        "redirect_uri": ru,
        "has_client": youtube.has_client(),
        "channel": None,
        "channel_error": None,
        "client_id_hint": "",
    }
    s = config.get_settings()
    cid, _ = config.yt_credentials()
    if cid:
        out["client_id_hint"] = cid[:12] + "..." if len(cid) > 15 else cid
    if out["connected"]:
        try:
            out["channel"] = youtube.get_channel_info()
        except Exception as e:  # noqa: BLE001
            out["channel_error"] = str(e)
            if isinstance(e, youtube.NotConnected):
                out["connected"] = False
    return out


@app.get("/api/youtube/auth-url")
def yt_auth_url(request: Request):
    ru = redirect_uri_for(request)
    try:
        return {"auth_url": youtube.auth_url(ru), "redirect_uri": ru}
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/oauth/callback", response_class=HTMLResponse)
def oauth_callback(request: Request, code: str | None = None, state: str | None = None,
                   error: str | None = None):
    if error:
        return _callback_page(False, "Google login cancel ho gaya ya fail hua: " + error[:160])
    if not code or not state or not youtube.check_state(state):
        return _callback_page(False, "Login link purana ho gaya. Wapas jao aur phir se 'YouTube se judo' dabao.")
    try:
        youtube.exchange_code(code, redirect_uri_for(request))
    except Exception as e:  # noqa: BLE001
        return _callback_page(False, str(e)[:300])
    return _callback_page(True, "YouTube jud gaya hai!")


def _callback_page(ok: bool, msg: str) -> HTMLResponse:
    color = "#16a34a" if ok else "#dc2626"
    target = "/?connected=1" if ok else "/?connect_error=1"
    html = f"""<!doctype html><html><head><meta charset="utf-8"><title>YouTube AI Agent</title>
<meta http-equiv="refresh" content="1;url={target}">
<style>body{{font-family:system-ui,sans-serif;background:#0f1115;color:#fff;display:flex;align-items:center;justify-content:center;height:100vh;margin:0}}
.box{{background:#1a1d24;padding:34px 40px;border-radius:16px;text-align:center;max-width:520px;border:1px solid #2a2f3a}}
h1{{font-size:22px;margin:0 0 10px;color:{color}}}p{{margin:0 0 16px;color:#c7ccd6}}a{{color:#ff4d4d}}</style></head>
<body><div class="box"><h1>{'✅' if ok else '⚠️'} {msg}</h1>
<p>Wapas ja rahe hain...</p><a href="{target}">Yahan click karo</a></div></body></html>"""
    return HTMLResponse(html)


@app.get("/api/youtube/export")
def yt_export():
    """GitHub secret ke liye ek JSON: client id/secret + token + settings."""
    if not youtube.is_connected():
        raise HTTPException(status_code=400, detail="Pehle YouTube se judo.")
    s = config.get_settings()
    cid, sec = config.yt_credentials()
    settings = {k: s.get(k) for k in (
        "niche", "language", "voice", "format", "scene_count", "privacy", "category_id",
        "made_for_kids", "auto_mode", "auto_upload", "posts_per_day", "topic_queue",
    )}
    blob = {"client_id": cid, "client_secret": sec, "token": youtube._load_token() or {}, "settings": settings}
    return {"setup": json.dumps(blob, separators=(",", ":"), ensure_ascii=False)}


@app.post("/api/youtube/disconnect")
def yt_disconnect():
    youtube.disconnect()
    return {"ok": True}


# ------------------------------------------------------------------ jobs
class JobCreate(BaseModel):
    topic: str | None = ""


class UploadRequest(BaseModel):
    title: str | None = None
    description: str | None = None
    privacy: str | None = None


@app.post("/api/jobs")
def create_job(body: JobCreate):
    topic = (body.topic or "").strip()[:150]
    job = jobs.create_job(topic)
    return job.to_dict()


@app.get("/api/jobs")
def list_jobs():
    return {"jobs": jobs.list_jobs()}


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str):
    job = jobs.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job nahi mila")
    return job.to_dict()


@app.post("/api/jobs/{job_id}/upload")
def upload_job(job_id: str, body: UploadRequest):
    try:
        job = jobs.start_upload(job_id, body.model_dump(exclude_none=True))
    except KeyError:
        raise HTTPException(status_code=404, detail="Job nahi mila")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return job.to_dict()


@app.get("/api/jobs/{job_id}/video")
def job_video(job_id: str):
    job = jobs.get_job(job_id)
    if not job or not job.video_file.exists():
        raise HTTPException(status_code=404, detail="Video nahi mili")
    return FileResponse(str(job.video_file), media_type="video/mp4", filename=f"{job_id}.mp4")


@app.get("/api/jobs/{job_id}/thumbnail")
def job_thumb(job_id: str):
    job = jobs.get_job(job_id)
    if not job or not job.thumb_file.exists():
        raise HTTPException(status_code=404, detail="Thumbnail nahi mila")
    return FileResponse(str(job.thumb_file), media_type="image/jpeg")
