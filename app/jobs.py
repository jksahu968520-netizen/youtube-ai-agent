"""Job manager: one job = script -> images -> voice -> video -> quality check -> upload."""
import json
import threading
import time
import uuid
import zlib

from . import ai, config, media, quality, video, youtube

_jobs: dict[str, "Job"] = {}
_lock = threading.Lock()
RUNNING = ("queued", "script", "images", "voice", "video")


class Job:
    def __init__(self, job_id: str, topic: str, source: str = "manual", guidance: str = "",
                 plan_reason: str = "", auto: bool = False, fmt: str | None = None):
        self.id = job_id
        self.dir = config.JOBS_DIR / job_id
        self.dir.mkdir(parents=True, exist_ok=True)
        self.topic = (topic or "").strip()
        self.fmt = fmt or config.get_settings().get("format", "short")
        self.status = "queued"
        self.progress = 0
        self.step = "Taiyari ho rahi hai..."
        self.error = None
        self.script = None
        self.quality = None
        self.source = source or "manual"
        self.plan_reason = plan_reason or ""
        self.guidance = guidance or ""
        self.auto = bool(auto)
        self.created_at = time.time()
        self.upload_status = None  # None | uploading | done | failed
        self.upload_error = None
        self.upload = None
        self.lock = threading.Lock()
        self._save()

    @property
    def video_file(self):
        return self.dir / "video.mp4"

    @property
    def thumb_file(self):
        return self.dir / "thumbnail.jpg"

    def update(self, **kw) -> None:
        with self.lock:
            for k, v in kw.items():
                setattr(self, k, v)
            self._save()

    def _save(self) -> None:
        data = {
            "id": self.id,
            "topic": self.topic,
            "format": self.fmt,
            "status": self.status,
            "progress": self.progress,
            "step": self.step,
            "error": self.error,
            "script": self.script,
            "quality": self.quality,
            "source": self.source,
            "plan_reason": self.plan_reason,
            "guidance": self.guidance,
            "auto": self.auto,
            "created_at": self.created_at,
            "upload_status": self.upload_status,
            "upload_error": self.upload_error,
            "upload": self.upload,
        }
        try:
            (self.dir / "job.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass

    def to_dict(self) -> dict:
        with self.lock:
            return {
                "id": self.id,
                "topic": self.topic,
                "format": self.fmt,
                "status": self.status,
                "progress": self.progress,
                "step": self.step,
                "error": self.error,
                "script": self.script,
                "quality": self.quality,
                "source": self.source,
                "plan_reason": self.plan_reason,
                "auto": self.auto,
                "created_at": self.created_at,
                "has_video": self.video_file.exists(),
                "has_thumbnail": self.thumb_file.exists(),
                "upload_status": self.upload_status,
                "upload_error": self.upload_error,
                "upload": self.upload,
            }


def _recent_titles(limit: int = 10) -> list[str]:
    with _lock:
        items = sorted(_jobs.values(), key=lambda j: j.created_at, reverse=True)
    out, seen = [], set()
    for j in items:
        sc = j.script or {}
        t = str(sc.get("title") or j.topic or "").strip()
        if t and t.lower() not in seen:
            seen.add(t.lower())
            out.append(t)
        if len(out) >= limit:
            break
    return out


def _run_pipeline(job: Job, settings: dict) -> None:
    try:
        fmt = job.fmt or settings.get("format", "short")
        voice = settings.get("voice") or "hi-IN-SwaraNeural"

        job.update(status="script", progress=3, step="Free AI se script likhi ja rahi hai...")
        script = ai.generate_script(
            job.topic or None, settings, guidance=job.guidance or "",
            avoid_titles=_recent_titles(),
        )
        (job.dir / "script.json").write_text(json.dumps(script, ensure_ascii=False, indent=2), encoding="utf-8")
        job.update(
            script=script, topic=script.get("topic") or job.topic, progress=12,
            step="Script taiyar hai. Ab tasveerein aur awaaz ban rahi hain...",
        )

        n = len(script["scenes"])
        iw, ih = (768, 1344) if fmt == "short" else (1344, 768)
        images, voices, durs, timings = [], [], [], []
        base_seed = zlib.crc32(job.id.encode("utf-8")) % 1_000_000
        for i, scene in enumerate(script["scenes"]):
            base_p = 12 + 53 * i / n
            job.update(status="images", progress=int(base_p),
                       step=f"Drishya {i + 1}/{n}: AI tasveer bana raha hai...")
            img = job.dir / f"image_{i}.jpg"
            media.generate_image(scene["image_prompt"], img, iw, ih, seed=(base_seed + i * 7919) % 1_000_000)
            job.update(status="voice", progress=int(base_p + 53 / n * 0.5),
                       step=f"Drishya {i + 1}/{n}: awaaz ban rahi hai...")
            wav = job.dir / f"voice_{i}.mp3"
            words = media.generate_voice(scene["text"], voice, wav)
            # shuru/ant ki extra silence hatao taaki scenes ke beech lamba gap na aaye
            use_wav = wav
            lead = 0.0
            try:
                wav_trim = job.dir / f"voice_{i}.wav"
                lead = video.trim_voice(wav, wav_trim)
                use_wav = wav_trim
            except Exception:
                use_wav = wav
                lead = 0.0
            durs.append(video.audio_duration(use_wav))
            shifted = []
            for w in (words or []):
                try:
                    shifted.append({"text": w["text"], "start": max(0.02, float(w["start"]) - lead),
                                    "end": max(0.06, float(w["end"]) - lead)})
                except Exception:
                    pass
            images.append(img)
            voices.append(use_wav)
            timings.append(shifted)

        job.update(status="video", progress=66, step="Video joda ja raha hai...")

        def vprog(p: float, msg: str):
            job.update(status="video", progress=66 + int(24 * p), step=msg)

        video.build_video(job.dir, script, images, voices, durs, fmt, progress=vprog, scene_timings=timings)

        job.update(status="video", progress=92, step="Quality check ho raha hai...")
        try:
            q = quality.check_job(job, settings)
        except Exception as e:  # noqa: BLE001
            q = {"ok": False, "checks": [{"name": "Quality check", "ok": False, "detail": str(e)[:160]}],
                 "checked_at": time.time()}

        if q["ok"]:
            step = "Video taiyar hai aur quality check pass ho gaya! Neeche dekho, phir post karo."
        else:
            bad = [c["name"] for c in q["checks"] if not c["ok"]]
            step = "Video taiyar hai, par quality check me dikkat hai: " + ", ".join(bad)
        job.update(status="ready", progress=100, quality=q, step=step)
    except Exception as e:  # noqa: BLE001
        job.update(status="failed", progress=100, error=str(e)[:800],
                   step="Kuch galat ho gaya: " + str(e)[:180])


def _do_upload(job: Job, overrides: dict, settings: dict) -> None:
    try:
        if not youtube.is_connected():
            raise youtube.NotConnected("Pehle YouTube se judo.")
        script = job.script or {}
        title = (overrides.get("title") or script.get("title") or job.topic or "Meri video").strip()
        desc = overrides.get("description")
        if desc is None:
            desc = script.get("description") or ""
        if desc and "#" not in desc and script.get("tags"):
            desc = desc.rstrip() + "\n\n" + " ".join("#" + str(t).replace(" ", "") for t in script["tags"][:5])
        privacy = overrides.get("privacy") or settings.get("privacy") or "public"
        res = youtube.upload_video(
            str(job.video_file), title, desc, script.get("tags") or [],
            category_id=settings.get("category_id", "22"),
            privacy=privacy,
            made_for_kids=bool(settings.get("made_for_kids", False)),
        )
        thumb_ok = youtube.set_thumbnail(res["video_id"], str(job.thumb_file)) if job.thumb_file.exists() else False
        res["thumbnail_set"] = thumb_ok
        res["requested_privacy"] = privacy
        res["title"] = title
        res["uploaded_at"] = time.time()
        # Pehle Auto Pilot ke state me upload likho, phir job ko "done" karo.
        # Isse runner/panel ko done dikhte hi uploads list bhi update mil jaati hai.
        try:
            from . import autopilot
            autopilot.record_upload(job, res)
        except Exception:
            pass
        job.update(upload=res, upload_status="done", upload_error=None)
    except Exception as e:  # noqa: BLE001
        job.update(upload_status="failed", upload_error=str(e)[:500])


# ------------------------------------------------------------------ manager
def _load_existing() -> None:
    if not config.JOBS_DIR.exists():
        return
    for d in sorted(config.JOBS_DIR.iterdir(), reverse=True):
        f = d / "job.json"
        if not f.exists():
            continue
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        job = Job.__new__(Job)
        job.id = data.get("id") or d.name
        job.dir = d
        job.lock = threading.Lock()
        job.topic = data.get("topic", "")
        job.fmt = data.get("format") or data.get("fmt") or "short"
        job.status = data.get("status", "failed")
        job.progress = data.get("progress", 0)
        job.step = data.get("step", "")
        job.error = data.get("error")
        job.script = data.get("script")
        job.quality = data.get("quality")
        job.source = data.get("source", "manual")
        job.plan_reason = data.get("plan_reason", "")
        job.guidance = data.get("guidance", "")
        job.auto = bool(data.get("auto", False))
        job.created_at = data.get("created_at", d.stat().st_mtime)
        job.upload = data.get("upload")
        job.upload_status = data.get("upload_status")
        job.upload_error = data.get("upload_error")
        if job.status in RUNNING:
            job.status = "failed"
            job.error = "Server restart ho gaya tha. Ye video dobara banao."
            job.step = job.error
        if job.upload_status == "uploading":
            job.upload_status = "failed"
            job.upload_error = "Upload beech me ruk gaya tha. Phir se post karo."
        job._save()
        _jobs[job.id] = job


_load_existing()


def create_job(topic: str, source: str = "manual", guidance: str = "", plan_reason: str = "",
               auto: bool = False, fmt: str | None = None) -> Job:
    job = Job(uuid.uuid4().hex[:10], topic or "", source=source, guidance=guidance,
              plan_reason=plan_reason, auto=auto, fmt=fmt)
    with _lock:
        _jobs[job.id] = job
    settings = config.get_settings()
    threading.Thread(target=_run_pipeline, args=(job, settings), daemon=True).start()
    return job


def get_job(job_id: str) -> Job | None:
    return _jobs.get(job_id)


def list_jobs() -> list[dict]:
    with _lock:
        jobs = sorted(_jobs.values(), key=lambda j: j.created_at, reverse=True)
    return [j.to_dict() for j in jobs[:40]]


def start_upload(job_id: str, overrides: dict) -> Job:
    job = _jobs.get(job_id)
    if not job:
        raise KeyError("Job nahi mila")
    if not job.video_file.exists():
        raise ValueError("Pehle video banao")
    with job.lock:
        if job.upload_status == "uploading":
            raise ValueError("Upload pehle se chal raha hai")
        if job.upload_status == "done":
            raise ValueError("Ye video pehle hi post ho chuki hai")
        job.upload_status = "uploading"
        job.upload_error = None
        job._save()
    settings = config.get_settings()
    threading.Thread(target=_do_upload, args=(job, overrides or {}, settings), daemon=True).start()
    return job
