"""YouTube Data API v3: Google login (OAuth), channel info, video upload, thumbnail."""
import hashlib
import hmac
import json
import os
import secrets
import time
from urllib.parse import urlencode

import requests

from . import config

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
API = "https://www.googleapis.com/youtube/v3"
UPLOAD_API = "https://www.googleapis.com/upload/youtube/v3"
ANALYTICS_API = "https://youtubeanalytics.googleapis.com/v2/reports"
SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/yt-analytics.readonly",
]
TOKEN_FILE = config.TOKENS_DIR / "youtube.json"
SECRET_FILE = config.DATA_DIR / ".secret"


class NotConnected(Exception):
    pass


class YouTubeError(Exception):
    pass


# ------------------------------------------------------------------ state + token
def _secret() -> str:
    if not SECRET_FILE.exists():
        SECRET_FILE.write_text(secrets.token_hex(32), encoding="utf-8")
        try:
            os.chmod(SECRET_FILE, 0o600)
        except OSError:
            pass
    return SECRET_FILE.read_text(encoding="utf-8").strip()


def make_state() -> str:
    ts = str(int(time.time()))
    sig = hmac.new(_secret().encode(), ts.encode(), hashlib.sha256).hexdigest()[:24]
    return f"{ts}.{sig}"


def check_state(state: str) -> bool:
    try:
        ts, sig = state.split(".", 1)
        if time.time() - int(ts) > 1200:
            return False
        want = hmac.new(_secret().encode(), ts.encode(), hashlib.sha256).hexdigest()[:24]
        return hmac.compare_digest(want, sig)
    except Exception:
        return False


def _load_token() -> dict | None:
    if not TOKEN_FILE.exists():
        return None
    try:
        return json.loads(TOKEN_FILE.read_text(encoding="utf-8"))
    except Exception:
        return None


def _save_token(tok: dict) -> None:
    TOKEN_FILE.write_text(json.dumps(tok), encoding="utf-8")
    try:
        os.chmod(TOKEN_FILE, 0o600)
    except OSError:
        pass


def is_connected() -> bool:
    tok = _load_token()
    return bool(tok and (tok.get("refresh_token") or tok.get("access_token")))


def disconnect() -> None:
    TOKEN_FILE.unlink(missing_ok=True)


def has_client() -> bool:
    cid, secret = config.yt_credentials()
    return bool(cid and secret)


def auth_url(redirect_uri: str) -> str:
    cid, secret = config.yt_credentials()
    if not cid or not secret:
        raise YouTubeError("Pehle Client ID aur Client Secret save karo.")
    params = {
        "client_id": cid,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": " ".join(SCOPES),
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "true",
        "state": make_state(),
    }
    return AUTH_URL + "?" + urlencode(params)


def exchange_code(code: str, redirect_uri: str) -> None:
    cid, secret = config.yt_credentials()
    r = requests.post(
        TOKEN_URL,
        data={
            "code": code,
            "client_id": cid,
            "client_secret": secret,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
        },
        timeout=60,
    )
    if r.status_code != 200:
        raise YouTubeError(_yt_error(r))
    data = r.json()
    old = _load_token() or {}
    tok = {
        "access_token": data["access_token"],
        "refresh_token": data.get("refresh_token") or old.get("refresh_token"),
        "expires_at": time.time() + int(data.get("expires_in", 3600)) - 60,
        "scope": data.get("scope", ""),
    }
    _save_token(tok)


def get_access_token(force: bool = False) -> str:
    tok = _load_token()
    if not tok or not (tok.get("refresh_token") or tok.get("access_token")):
        raise NotConnected("Pehle YouTube se judo.")
    if not force and tok.get("access_token") and tok.get("expires_at", 0) > time.time():
        return tok["access_token"]
    if not tok.get("refresh_token"):
        raise NotConnected("YouTube login expire ho gaya. Phir se 'YouTube se judo' dabao.")
    cid, secret = config.yt_credentials()
    r = requests.post(
        TOKEN_URL,
        data={
            "client_id": cid,
            "client_secret": secret,
            "refresh_token": tok["refresh_token"],
            "grant_type": "refresh_token",
        },
        timeout=60,
    )
    if r.status_code != 200:
        raise NotConnected("YouTube login expire ho gaya. Phir se 'YouTube se judo' dabao.")
    data = r.json()
    tok["access_token"] = data["access_token"]
    tok["expires_at"] = time.time() + int(data.get("expires_in", 3600)) - 60
    if data.get("refresh_token"):
        tok["refresh_token"] = data["refresh_token"]
    _save_token(tok)
    return tok["access_token"]


# ------------------------------------------------------------------ helpers
def _yt_error(resp) -> str:
    msg, reasons = "", []
    try:
        j = resp.json()
        err = j.get("error", {})
        if isinstance(err, str):
            msg = err
        else:
            msg = err.get("message") or str(j)[:300]
            reasons = [e.get("reason", "") for e in err.get("errors", [])]
        if not msg:
            msg = j.get("error_description") or str(j)[:300]
    except Exception:
        msg = (resp.text or "")[:300]
    low = msg.lower()
    if resp.status_code == 401:
        return "YouTube login expire ho gaya. Phir se 'YouTube se judo' dabao."
    if "quota" in low or "quotaexceeded" in [r.lower() for r in reasons]:
        return "YouTube ki daily limit (quota) khatam ho gayi. Kal phir try karo."
    if "uploadlimit" in low or "exceeded the number of videos" in low:
        return "Channel ki daily upload limit puri ho gayi. Kal phir try karo."
    if "disabled" in low and "youtube" in low:
        return "YouTube Data API v3 enable nahi hai. Google Cloud Console me enable karo."
    if "redirect_uri_mismatch" in low:
        return "Redirect URI match nahi hua. Google Cloud Console me wahi link daalo jo is page par dikha hai."
    if "invalid_grant" in low or "invalid_client" in low:
        return "Google login fail hua. Client ID / Client Secret check karo."
    return f"YouTube error ({resp.status_code}): {msg[:250]}"


def _api_get_abs(url: str, params: dict) -> dict:
    token = get_access_token()
    for attempt in range(2):
        r = requests.get(url, params=params,
                         headers={"Authorization": f"Bearer {token}"}, timeout=30)
        if r.status_code == 401 and attempt == 0:
            token = get_access_token(force=True)
            continue
        if r.status_code != 200:
            raise YouTubeError(_yt_error(r))
        return r.json()
    raise YouTubeError("YouTube se data nahi mila.")


def _api_get(path: str, params: dict) -> dict:
    return _api_get_abs(f"{API}/{path}", params)


def get_video_stats(video_ids: list[str]) -> dict:
    """Views/likes/comments for many videos at once. Returns {video_id: {...}}."""
    ids = [str(v) for v in video_ids if v]
    out: dict[str, dict] = {}
    for i in range(0, len(ids), 50):
        data = _api_get("videos", {"part": "snippet,statistics,status", "id": ",".join(ids[i:i + 50])})
        for v in data.get("items", []):
            s = v.get("statistics", {})
            out[v["id"]] = {
                "views": int(s.get("viewCount", 0) or 0),
                "likes": int(s.get("likeCount", 0) or 0),
                "comments": int(s.get("commentCount", 0) or 0),
                "title": v.get("snippet", {}).get("title", ""),
                "published_at": v.get("snippet", {}).get("publishedAt", ""),
                "privacy": v.get("status", {}).get("privacyStatus", ""),
            }
    return out


def get_analytics(days: int = 28) -> dict:
    """Watch time and subscriber changes from YouTube Analytics (last N days).

    Shorts feed views counted here play time does NOT count toward the 4,000
    public watch-hours goal; YouTube counts those hours separately.
    """
    from datetime import date, timedelta

    end = date.today()
    start = end - timedelta(days=max(1, days) - 1)
    base = {"ids": "channel==MINE", "startDate": str(start), "endDate": str(end)}
    totals_raw = _api_get_abs(ANALYTICS_API, {
        **base,
        "metrics": "views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage,subscribersGained,subscribersLost",
    })
    cols = [c.get("name") for c in totals_raw.get("columnHeaders", [])]
    row = (totals_raw.get("rows") or [[0] * len(cols)])[0]
    totals = {name: row[i] if i < len(row) else 0 for i, name in enumerate(cols)}

    videos: dict[str, dict] = {}
    try:
        vraw = _api_get_abs(ANALYTICS_API, {
            **base,
            "dimensions": "video",
            "metrics": "views,estimatedMinutesWatched,averageViewDuration,averageViewPercentage,likes,comments",
            "sort": "-views",
            "maxResults": "50",
        })
        vcols = [c.get("name") for c in vraw.get("columnHeaders", [])]
        for r in vraw.get("rows") or []:
            item = {name: r[i] if i < len(r) else 0 for i, name in enumerate(vcols)}
            vid = str(item.get("video", ""))
            if vid:
                videos[vid] = item
    except Exception:
        pass
    return {"start_date": str(start), "end_date": str(end), "totals": totals, "videos": videos}


def get_channel_info() -> dict:
    data = _api_get("channels", {"part": "snippet,statistics,contentDetails", "mine": "true"})
    items = data.get("items") or []
    if not items:
        raise YouTubeError("Is Google account par koi YouTube channel nahi mila.")
    ch = items[0]
    sn = ch.get("snippet", {})
    st = ch.get("statistics", {})
    uploads = ch.get("contentDetails", {}).get("relatedPlaylists", {}).get("uploads")

    recent = []
    if uploads:
        try:
            pl = _api_get("playlistItems", {"part": "contentDetails", "playlistId": uploads, "maxResults": "12"})
            ids = [it.get("contentDetails", {}).get("videoId") for it in pl.get("items", [])]
            ids = [i for i in ids if i]
            if ids:
                vs = _api_get("videos", {"part": "snippet,statistics,status", "id": ",".join(ids)})
                for v in vs.get("items", []):
                    s = v.get("statistics", {})
                    recent.append({
                        "id": v["id"],
                        "title": v["snippet"].get("title", ""),
                        "published_at": v["snippet"].get("publishedAt", ""),
                        "views": int(s.get("viewCount", 0) or 0),
                        "likes": int(s.get("likeCount", 0) or 0),
                        "privacy": v.get("status", {}).get("privacyStatus", ""),
                        "thumbnail": v["snippet"].get("thumbnails", {}).get("medium", {}).get("url", ""),
                    })
        except Exception:
            pass

    return {
        "title": sn.get("title", "Meri Channel"),
        "avatar": sn.get("thumbnails", {}).get("default", {}).get("url", ""),
        "subscribers": int(st.get("subscriberCount", 0) or 0),
        "views": int(st.get("viewCount", 0) or 0),
        "video_count": int(st.get("videoCount", 0) or 0),
        "custom_url": sn.get("customUrl", ""),
        "recent": recent,
    }


# ------------------------------------------------------------------ upload
def upload_video(file_path: str, title: str, description: str, tags: list[str],
                 category_id: str = "22", privacy: str = "public",
                 made_for_kids: bool = False) -> dict:
    size = os.path.getsize(file_path)
    if size == 0:
        raise YouTubeError("Video file khali hai.")
    if privacy not in ("public", "unlisted", "private"):
        privacy = "private"
    meta = {
        "snippet": {
            "title": (title or "Meri video")[:100],
            "description": (description or "")[:4900],
            "tags": [str(t) for t in (tags or [])][:40],
            "categoryId": str(category_id or "22"),
        },
        "status": {
            "privacyStatus": privacy,
            "selfDeclaredMadeForKids": bool(made_for_kids),
        },
    }
    token = get_access_token()
    session_url = None
    for attempt in range(2):
        r = requests.post(
            f"{UPLOAD_API}/videos",
            params={"uploadType": "resumable", "part": "snippet,status"},
            json=meta,
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json; charset=UTF-8",
                "X-Upload-Content-Length": str(size),
                "X-Upload-Content-Type": "video/mp4",
            },
            timeout=60,
        )
        if r.status_code == 401 and attempt == 0:
            token = get_access_token(force=True)
            continue
        if r.status_code not in (200, 201) or not r.headers.get("Location"):
            raise YouTubeError(_yt_error(r))
        session_url = r.headers["Location"]
        break
    if not session_url:
        raise YouTubeError("Upload session nahi bani.")

    with open(file_path, "rb") as f:
        put = requests.put(
            session_url, data=f,
            headers={"Content-Type": "video/mp4", "Content-Length": str(size)},
            timeout=900,
        )
    if put.status_code not in (200, 201):
        raise YouTubeError(_yt_error(put))
    res = put.json()
    vid = res.get("id")
    if not vid:
        raise YouTubeError("YouTube ne video ID nahi di.")
    return {
        "video_id": vid,
        "url": f"https://www.youtube.com/watch?v={vid}",
        "shorts_url": f"https://www.youtube.com/shorts/{vid}",
        "privacy": res.get("status", {}).get("privacyStatus", privacy),
        "upload_status": res.get("status", {}).get("uploadStatus", ""),
        "title": res.get("snippet", {}).get("title", title),
    }


def set_thumbnail(video_id: str, thumb_path: str) -> bool:
    """Best effort: custom thumbnails need a verified channel."""
    try:
        token = get_access_token()
        with open(thumb_path, "rb") as f:
            r = requests.post(
                f"{UPLOAD_API}/thumbnails/set", params={"videoId": video_id},
                headers={"Authorization": f"Bearer {token}", "Content-Type": "image/jpeg"},
                data=f, timeout=90,
            )
        return r.status_code in (200, 201)
    except Exception:
        return False
