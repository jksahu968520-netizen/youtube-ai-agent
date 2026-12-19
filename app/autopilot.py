"""Auto Pilot: banao -> quality check -> upload -> views dekho -> jeetne wale topic par phir banao.

Ye module background me chalta hai. Har 15 second me ek tick hota hai:
- YouTube juda hai ya nahi
- views/stats refresh (har 15 minute)
- ready video quality pass ho to upload
- schedule ke hisaab se nayi video ka topic chuno aur job shuru karo
"""
import json
import threading
import time
from datetime import datetime, timedelta, timezone

from . import config, jobs, youtube

STATE_FILE = config.DATA_DIR / "autopilot.json"
IST = timezone(timedelta(hours=5, minutes=30))
TICK_SECONDS = 15
SYNC_SECONDS = 900
SHORTS_TARGET = 10_000_000  # 1 crore Shorts views (YPP ka Shorts route)
SUBS_TARGET = 1000
WATCH_HOURS_TARGET = 4000

DEFAULT_STATE = {
    "uploads": [],
    "log": [],
    "last_sync": 0,
    "last_plan": None,
    "plan_count": 0,
    "top_streak": 0,
    "skipped": [],
    "consecutive_failures": 0,
    "retry_after": 0,
    "waiting_for_connect": False,
    "paused_reason": "",
    "channel": None,
    "analytics": None,
    "analytics_error": "",
    "channel_error": "",
}

_lock = threading.RLock()
_tick_lock = threading.Lock()
_wake = threading.Event()
_started = False


class AutoError(Exception):
    pass


# ------------------------------------------------------------------ state helpers
def _read_state() -> dict:
    data = json.loads(json.dumps(DEFAULT_STATE))
    if STATE_FILE.exists():
        try:
            loaded = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data.update(loaded)
        except Exception:
            pass
    for k in ("uploads", "log", "skipped"):
        if not isinstance(data.get(k), list):
            data[k] = []
    return data


def _write_state(state: dict) -> None:
    try:
        tmp = STATE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(STATE_FILE)
    except Exception:
        pass


def _mutate(fn):
    """Read-modify-write state safely. fn(state) ka return value wapas milta hai."""
    with _lock:
        st = _read_state()
        result = fn(st)
        _write_state(st)
        return result


def _add_log(st: dict, msg: str) -> None:
    st.setdefault("log", []).insert(0, {"ts": time.time(), "msg": str(msg)[:260]})
    st["log"] = st["log"][:50]


def _log(msg: str) -> None:
    _mutate(lambda st: _add_log(st, msg))


def _pause(reason: str) -> None:
    config.save_settings({"auto_mode": False})

    def fn(st):
        st["paused_reason"] = reason
        _add_log(st, reason)

    _mutate(fn)


# ------------------------------------------------------------------ stats / planning
def _top_upload(uploads: list[dict]) -> dict | None:
    if not uploads:
        return None
    return max(uploads, key=lambda u: (int(u.get("views", 0) or 0), int(u.get("likes", 0) or 0),
                                       float(u.get("published_at", 0) or 0)))


def _posts_today(uploads: list[dict]) -> int:
    today = datetime.now(IST).date()
    n = 0
    for u in uploads:
        try:
            if datetime.fromtimestamp(float(u.get("published_at", 0) or 0), IST).date() == today:
                n += 1
        except Exception:
            pass
    return n


def choose_plan(state: dict, settings: dict) -> dict:
    """Agli video ka topic chuno: user queue -> top video -> naya topic."""
    queue = [line.strip() for line in str(settings.get("topic_queue") or "").splitlines() if line.strip()]
    if queue:
        return {
            "source": "queue",
            "topic": queue[0][:140],
            "guidance": "The channel owner chose this topic. Make it fresh, specific and high-curiosity.",
            "reason": "Aapke diye topic queue se.",
        }

    uploads = state.get("uploads") or []
    top = _top_upload(uploads)
    top_streak = int(state.get("top_streak", 0) or 0)
    explore_turn = int(state.get("plan_count", 0) or 0) % 3 == 2
    if top and int(top.get("views", 0) or 0) > 0 and not explore_turn and top_streak < 2:
        title = str(top.get("title") or top.get("topic") or "")[:120]
        return {
            "source": "top",
            "topic": str(top.get("topic") or top.get("title") or "")[:140],
            "guidance": (
                f"The last video on this topic got {int(top.get('views', 0))} views. "
                f"Make a NEW video on the SAME winning topic, but with a fresh angle, a different story or a new insight. "
                f"Do not repeat the old title, old opening or old script. Old title: {title}"
            ),
            "reason": f"Sabse zyada views ({int(top.get('views', 0))}) wali video ka topic: {title[:70]}",
        }

    return {
        "source": "ai",
        "topic": "",
        "guidance": (
            "Pick a fresh, high-curiosity, trending-style topic in this niche for Indian viewers. "
            "Think like a viewer scrolling Shorts: what would make them stop and watch? "
            "Choose a different topic from the recent videos."
        ),
        "reason": "Naya topic test ho raha hai (curiosity + trending angle).",
    }


def _avoid_titles(state: dict) -> list[str]:
    titles, seen = [], set()
    for u in sorted(state.get("uploads") or [], key=lambda x: float(x.get("published_at", 0) or 0), reverse=True):
        t = str(u.get("title") or "").strip()
        if t and t.lower() not in seen:
            seen.add(t.lower())
            titles.append(t)
    for j in jobs.list_jobs():
        t = str((j.get("script") or {}).get("title") or j.get("topic") or "").strip()
        if t and t.lower() not in seen:
            seen.add(t.lower())
            titles.append(t)
        if len(titles) >= 10:
            break
    return titles[:10]


def _sync_core() -> dict:
    """Network se stats laao aur state me save karo. _tick_lock ke andar call hota hai."""
    now = time.time()
    state = _read_state()
    ids = [str(u.get("video_id")) for u in state["uploads"] if u.get("video_id")]

    updates: dict = {}
    if ids:
        try:
            updates = youtube.get_video_stats(ids)
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": str(e)[:250]}

    analytics, analytics_err = None, ""
    try:
        analytics = youtube.get_analytics(28)
    except Exception as e:  # noqa: BLE001
        analytics_err = str(e)[:200]

    channel, channel_err = None, ""
    try:
        channel = youtube.get_channel_info()
    except Exception as e:  # noqa: BLE001
        channel_err = str(e)[:200]

    def apply(st: dict) -> dict:
        st["last_sync"] = now
        for u in st["uploads"]:
            s = updates.get(str(u.get("video_id")))
            if not s:
                continue
            u["views"] = int(s.get("views", 0) or 0)
            u["likes"] = int(s.get("likes", 0) or 0)
            u["comments"] = int(s.get("comments", 0) or 0)
            if s.get("title") and not u.get("title"):
                u["title"] = s["title"]
            if s.get("privacy"):
                u["privacy"] = s["privacy"]
        if analytics:
            st["analytics"] = analytics
            # per-video watch time bhi uploads me daal do
            vids = (analytics.get("videos") or {})
            for u in st["uploads"]:
                v = vids.get(str(u.get("video_id")))
                if v:
                    u["watch_minutes"] = round(float(v.get("estimatedMinutesWatched", 0) or 0), 1)
                    u["avg_view_pct"] = round(float(v.get("averageViewPercentage", 0) or 0), 1)
        st["analytics_error"] = analytics_err
        if channel:
            st["channel"] = channel
        st["channel_error"] = channel_err
        return {"uploads": list(st["uploads"]), "channel": channel}

    out = _mutate(apply)
    return {"ok": True, "top": _top_upload(out["uploads"]), "channel": out["channel"],
            "analytics_error": analytics_err, "channel_error": channel_err}


def sync_stats(force: bool = True) -> dict:
    """Public: YouTube se fresh stats laao."""
    if not youtube.is_connected():
        return {"ok": False, "error": "Pehle YouTube se judo."}
    if not _tick_lock.acquire(timeout=120):
        return {"ok": False, "error": "Stats pehle se refresh ho rahe hain."}
    try:
        res = _sync_core()
    finally:
        _tick_lock.release()
    if res.get("ok"):
        top = res.get("top")
        if top and int(top.get("views", 0) or 0) > 0:
            _log(f"Stats refresh hue. Top video: {str(top.get('title', ''))[:50]} ({int(top.get('views', 0))} views)")
        else:
            _log("Stats refresh hue. Abhi views ka data nahi hai.")
        # reset failure count after a successful network sync? No: upload failures are counted separately.
    return res


def record_upload(job, res: dict) -> None:
    """jobs._do_upload upload ke baad ye call karta hai."""
    settings = config.get_settings()
    script = getattr(job, "script", None) or {}
    video_id = str(res.get("video_id") or "")
    if not video_id:
        return
    published_at = float(res.get("uploaded_at") or time.time())

    def fn(st: dict):
        if any(str(u.get("video_id")) == video_id for u in st["uploads"]):
            return
        st["uploads"].append({
            "video_id": video_id,
            "job_id": job.id,
            "title": res.get("title") or script.get("title") or "",
            "topic": script.get("topic") or job.topic or "",
            "format": getattr(job, "fmt", None) or settings.get("format", "short"),
            "privacy": res.get("privacy") or "",
            "requested_privacy": res.get("requested_privacy") or "",
            "url": res.get("url") or f"https://www.youtube.com/watch?v={video_id}",
            "shorts_url": res.get("shorts_url") or f"https://www.youtube.com/shorts/{video_id}",
            "published_at": published_at,
            "views": 0,
            "likes": 0,
            "comments": 0,
            "auto": bool(getattr(job, "auto", False)),
        })
        st["consecutive_failures"] = 0
        st["retry_after"] = 0
        st["paused_reason"] = ""
        _add_log(st, f"Video upload ho gayi: {str(res.get('title') or '')[:70]}")

    _mutate(fn)


# ------------------------------------------------------------------ tick / loop
def _tick_locked(force: bool = False) -> None:
    settings = config.get_settings()
    if not settings.get("auto_mode") and not force:
        return

    if not youtube.is_connected():
        def mark(st):
            if not st.get("waiting_for_connect"):
                st["waiting_for_connect"] = True
                _add_log(st, "YouTube se judo hone ka intezaar hai. Judte hi Auto Pilot shuru ho jayega.")
        _mutate(mark)
        return

    def connected(st):
        if st.get("waiting_for_connect"):
            st["waiting_for_connect"] = False
            st["paused_reason"] = ""
            _add_log(st, "YouTube jud gaya. Auto Pilot chalu!")

    _mutate(connected)
    state = _read_state()

    # 1) stats refresh (har 15 min, ya jab manually force kiya ho)
    if force or time.time() - float(state.get("last_sync", 0) or 0) > SYNC_SECONDS:
        res = _sync_core()
        if res.get("ok"):
            top = res.get("top")
            if force or (top and int(top.get("views", 0) or 0) > 0):
                if top and int(top.get("views", 0) or 0) > 0:
                    _log(f"Stats refresh hue. Top video: {str(top.get('title', ''))[:50]} ({int(top.get('views', 0))} views)")
                else:
                    _log("Stats refresh hue. Abhi views ka data nahi hai.")
        else:
            _log("Stats refresh fail hua: " + str(res.get("error"))[:140])
        state = _read_state()

    # 2) koi auto job pehle se chal rahi ho to wait karo
    auto_jobs = [j for j in jobs.list_jobs() if j.get("auto")]
    if any(j.get("status") in jobs.RUNNING for j in auto_jobs):
        return
    if any(j.get("upload_status") == "uploading" for j in auto_jobs):
        return

    # 3) ready video -> quality pass + auto_upload on -> upload
    ready = next((j for j in auto_jobs if j.get("status") == "ready"
                  and j.get("upload_status") is None and j["id"] not in state["skipped"]), None)
    if ready:
        if not (ready.get("quality") or {}).get("ok"):
            bad = [c.get("name", "") for c in (ready.get("quality") or {}).get("checks", []) if not c.get("ok")]
            reason = ", ".join(bad)[:110] or "quality check fail"

            def on_bad(st):
                if ready["id"] in st["skipped"]:
                    return ""
                st["skipped"].append(ready["id"])
                st["consecutive_failures"] = int(st.get("consecutive_failures", 0) or 0) + 1
                _add_log(st, "Quality fail, upload nahi kiya: " + reason)
                if st["consecutive_failures"] >= 2:
                    return "pause"
                st["retry_after"] = time.time() + 600
                return ""

            result = _mutate(on_bad)
            if result == "pause":
                _pause("Do videos quality check me fail hui. Auto mode band. Quality check dekho.")
            return
        if not settings.get("auto_upload"):
            return  # aapke approve karne ka intezaar
        title = str((ready.get("script") or {}).get("title") or "")[:70]
        try:
            jobs.start_upload(ready["id"], {"auto": True})
        except Exception as e:  # noqa: BLE001
            _log("Upload shuru nahi hua: " + str(e)[:140])
            return
        _log("Quality pass! Upload shuru: " + title)
        return

    # 4) fail hui video (pipeline error)
    failed = next((j for j in auto_jobs if j.get("status") == "failed"
                   and j["id"] not in state["skipped"]), None)
    if failed:
        err = str(failed.get("error") or failed.get("step") or "anjaan error")[:140]

        def on_fail(st):
            if failed["id"] in st["skipped"]:
                return ""
            st["skipped"].append(failed["id"])
            st["consecutive_failures"] = int(st.get("consecutive_failures", 0) or 0) + 1
            _add_log(st, "Video nahi ban payi: " + err)
            if st["consecutive_failures"] >= 2:
                return "pause"
            st["retry_after"] = time.time() + 600
            return ""

        result = _mutate(on_fail)
        if result == "pause":
            _pause("Do videos lagatar fail hui. Auto mode band. Error: " + err[:90])
        return

    # 5) upload fail hua
    upload_failed = next((j for j in auto_jobs if j.get("upload_status") == "failed"
                          and j["id"] not in state["skipped"]), None)
    if upload_failed:
        err = str(upload_failed.get("upload_error") or "anjaan error")[:140]

        def on_uf(st):
            if upload_failed["id"] in st["skipped"]:
                return ""
            st["skipped"].append(upload_failed["id"])
            st["consecutive_failures"] = int(st.get("consecutive_failures", 0) or 0) + 1
            _add_log(st, "Upload fail hua: " + err)
            if st["consecutive_failures"] >= 2:
                return "pause"
            st["retry_after"] = time.time() + 900
            return ""

        result = _mutate(on_uf)
        if result == "pause":
            _pause("Upload do baar fail hua. Auto mode band. Error: " + err[:90])
        return

    # 6) retry ke baad ka intezaar
    if not force and time.time() < float(state.get("retry_after", 0) or 0):
        return

    # 7) posting schedule (IST ke hisaab se)
    uploads = state.get("uploads") or []
    pday = max(1, min(5, int(settings.get("posts_per_day", 3) or 3)))
    if not force:
        now_ist = datetime.now(IST)
        if uploads and not (7 <= now_ist.hour < 23):
            return
        if _posts_today(uploads) >= pday:
            return
        if uploads:
            last_ts = max(float(u.get("published_at", 0) or 0) for u in uploads)
            if time.time() - last_ts < 86400.0 / pday:
                return

    # 8) nayi video ka plan banao aur job shuru karo
    plan = choose_plan(state, settings)
    if plan["source"] == "queue":
        queue = [line.strip() for line in str(settings.get("topic_queue") or "").splitlines() if line.strip()]
        if queue:
            config.save_settings({"topic_queue": "\n".join(queue[1:])})
    job = jobs.create_job(
        plan["topic"], source=plan["source"], guidance=plan["guidance"],
        plan_reason=plan["reason"], auto=True, fmt=settings.get("format", "short"),
    )

    def on_create(st):
        st["plan_count"] = int(st.get("plan_count", 0) or 0) + 1
        st["top_streak"] = (int(st.get("top_streak", 0) or 0) + 1) if plan["source"] == "top" else 0
        st["last_plan"] = {"source": plan["source"], "topic": plan["topic"], "reason": plan["reason"],
                           "job_id": job.id, "at": time.time()}
        _add_log(st, f"Nayi video shuru [{plan['source']}]: {job.topic or 'AI topic chun raha hai'}")

    _mutate(on_create)


def _tick_once(force: bool = False) -> None:
    if not _tick_lock.acquire(blocking=False):
        return
    try:
        _tick_locked(force)
    finally:
        _tick_lock.release()


def run_now() -> dict:
    """Manually 'abhi ek video banao'. Schedule ko ignore karta hai."""
    if not youtube.is_connected():
        raise AutoError("Pehle YouTube se judo. Uske baad Auto Pilot khud video banayega aur upload karega.")
    if not _tick_lock.acquire(blocking=False):
        return {"ok": True, "message": "Agent abhi kisi kaam me hai. Thodi der baad try karo.", "job": None}
    try:
        before = {j["id"] for j in jobs.list_jobs()}
        _tick_locked(force=True)
        newest = [j for j in jobs.list_jobs() if j["id"] not in before and j.get("auto")]
    finally:
        _tick_lock.release()
    if newest:
        job = newest[0]
        topic = job.get("topic") or "AI topic chun raha hai"
        return {"ok": True, "message": f"Nayi video shuru ho gayi: {topic}", "job": job}
    return {"ok": True, "message": "Auto Pilot ne abhi nayi video shuru nahi ki. Ho sakta hai koi video upload ho rahi ho ya quality check me ruki ho. Log dekho.", "job": None}


def wake() -> None:
    _wake.set()


def _loop() -> None:
    _wake.wait(5)
    while True:
        try:
            _wake.clear()
            _tick_once()
        except Exception as e:  # noqa: BLE001
            try:
                _log("Auto Pilot error: " + str(e)[:160])
            except Exception:
                pass
        _wake.wait(TICK_SECONDS)


def start() -> None:
    global _started
    if _started:
        return
    _started = True
    threading.Thread(target=_loop, name="autopilot", daemon=True).start()


# ------------------------------------------------------------------ status for UI
def status_payload() -> dict:
    with _lock:
        state = _read_state()
    settings = config.get_settings()
    connected = youtube.is_connected()
    uploads = sorted(state["uploads"], key=lambda u: (int(u.get("views", 0) or 0), float(u.get("published_at", 0) or 0)),
                     reverse=True)
    top = _top_upload(state["uploads"])
    channel = state.get("channel") or {}
    totals = ((state.get("analytics") or {}).get("totals") or {})
    subs = int(channel.get("subscribers", 0) or 0)
    watch_hours = round(float(totals.get("estimatedMinutesWatched", 0) or 0) / 60.0, 1) if totals else None
    shorts_views = sum(int(u.get("views", 0) or 0) for u in uploads if (u.get("format") or "short") == "short")
    pday = max(1, min(5, int(settings.get("posts_per_day", 3) or 3)))
    next_post_at = None
    if connected and settings.get("auto_mode"):
        if state["uploads"]:
            last_ts = max(float(u.get("published_at", 0) or 0) for u in state["uploads"])
            next_post_at = last_ts + 86400.0 / pday
        else:
            next_post_at = time.time()

    return {
        "settings": {k: settings.get(k) for k in ("auto_mode", "auto_upload", "posts_per_day", "topic_queue")},
        "connected": connected,
        "goals": {
            "subscribers": {"value": subs, "target": SUBS_TARGET},
            "watch_hours": {"value": watch_hours, "target": WATCH_HOURS_TARGET},
            "shorts_views": {"value": shorts_views, "target": SHORTS_TARGET},
            "posts_today": _posts_today(state["uploads"]),
            "posts_per_day": pday,
        },
        "top": top,
        "uploads": uploads[:40],
        "last_plan": state.get("last_plan"),
        "last_sync": state.get("last_sync", 0),
        "waiting_for_connect": bool(state.get("waiting_for_connect")),
        "paused_reason": state.get("paused_reason", ""),
        "analytics_error": state.get("analytics_error", ""),
        "channel_error": state.get("channel_error", ""),
        "log": (state.get("log") or [])[:12],
        "next_post_at": next_post_at,
        "server_time": time.time(),
    }
