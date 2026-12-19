"""Quality gate: har video upload se pehle technical + script check se guzarti hai."""
import re
import subprocess
import time

from . import config, video

BAD_PHRASES = [
    "as an ai", "language model", "chatgpt", "main ek ai hoon", "main ek artificial intelligence",
    "एआई असिस्टेंट", "मैं एक एआई हूँ", "मैं एक आर्टिफिशियल इंटेलिजेंस",
]
BAD_NARRATION_CHARS = ["...", "…", "—", "(pause", "[pause", "{", "}"]
EMOJI_RE = re.compile(r"[\U0001F000-\U0001FFFF\u2600-\u27BF\uFE0F\u200D]")


def _words(text: str) -> list[str]:
    return [w for w in re.split(r"\s+", (text or "").strip()) if w]


def _ffmpeg_info(path: str) -> str:
    proc = subprocess.run(
        [video.ffmpeg_exe(), "-hide_banner", "-i", str(path)],
        capture_output=True, text=True, timeout=60,
    )
    return (proc.stderr or "") + (proc.stdout or "")


def _find_silences(path: str) -> tuple[list[tuple[float, float]], float]:
    """Return (silences, duration). Silence = >=1.3 sec below -38 dB."""
    proc = subprocess.run(
        [video.ffmpeg_exe(), "-hide_banner", "-nostats", "-i", str(path),
         "-af", "silencedetect=noise=-38dB:d=1.3", "-f", "null", "-"],
        capture_output=True, text=True, timeout=300,
    )
    err = proc.stderr or ""
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", err)
    dur = 0.0
    if m:
        dur = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    silences = []
    start = None
    for line in err.splitlines():
        sm = re.search(r"silence_start:\s*(-?\d+(?:\.\d+)?)", line)
        if sm:
            start = max(0.0, float(sm.group(1)))
        em = re.search(r"silence_end:\s*(-?\d+(?:\.\d+)?)", line)
        if em and start is not None:
            silences.append((start, float(em.group(1))))
            start = None
    if start is not None and dur:
        silences.append((start, dur))
    return silences, dur


def check_job(job, settings: dict | None = None) -> dict:
    checks: list[dict] = []

    def add(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"name": name, "ok": bool(ok), "detail": detail})

    settings = settings or config.get_settings()
    fmt = getattr(job, "fmt", None) or settings.get("format", "short")
    script = getattr(job, "script", None) or {}

    # ---------------- script
    title = str(script.get("title") or "").strip()
    add("Title", 10 <= len(title) <= 95, f"{len(title)} akshar (10-95 chahiye)")

    scenes = script.get("scenes") or []
    add("Scenes", len(scenes) >= 3, f"{len(scenes)} scenes mile")
    texts = [str(s.get("text") or "").strip() for s in scenes if isinstance(s, dict)]
    all_text = " ".join(texts)
    total_words = len(_words(all_text))
    short_scenes = [i + 1 for i, t in enumerate(texts) if len(_words(t)) < 4]
    add("Narration length", total_words >= 30 and not short_scenes,
        f"{total_words} words" + (f"; chhote scenes: {short_scenes}" if short_scenes else ""))
    add("Thumbnail text", 1 <= len(_words(script.get("thumb_text") or "")) <= 6,
        f"'{script.get('thumb_text') or ''}'")

    low = (title + " " + all_text).lower()
    bad = [p for p in BAD_PHRASES if p in low]
    add("AI jaisi baat nahi", not bad, ("Mile: " + ", ".join(bad)) if bad else "Theek hai")

    punct_bad = [c for c in BAD_NARRATION_CHARS if c in all_text]
    add("Awaaz ki punctuation", not punct_bad, ("Mile: " + " ".join(punct_bad)) if punct_bad else "Theek hai")
    add("Narration me emoji nahi", not EMOJI_RE.search(all_text), "Theek hai" if not EMOJI_RE.search(all_text) else "Emoji mile")

    # ---------------- video file
    vp = getattr(job, "video_file", None)
    if vp and vp.exists() and vp.stat().st_size > 150_000:
        try:
            info = _ffmpeg_info(vp)
            has_v = "Video: h264" in info
            has_a = "Audio: aac" in info
            add("Video format", has_v and has_a, "H.264 + AAC" if has_v and has_a else "Codec galat hai")
            want = (1080, 1920) if fmt != "landscape" else (1920, 1080)
            res_m = re.search(r"Video:.*?,\s*(\d{2,5})x(\d{2,5})", info)
            got = (int(res_m.group(1)), int(res_m.group(2))) if res_m else None
            add("Resolution", got == want, f"{got[0]}x{got[1]}" if got else "Nahi mila")
            dur_m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", info)
            dur = (int(dur_m.group(1)) * 3600 + int(dur_m.group(2)) * 60 + float(dur_m.group(3))) if dur_m else 0.0
            add("Duration", 8 <= dur <= 190, f"{dur:.1f} sec")
            silences, _ = _find_silences(str(vp))
            gaps = [(s, e) for s, e in silences if s > 0.3 and (dur == 0 or e < dur - 0.3)]
            add("Awaaz me lambi chuppi nahi", not gaps,
                "Theek hai" if not gaps else f"{max(e - s for s, e in gaps):.1f} sec ki chuppi mili")
        except Exception as e:  # noqa: BLE001
            add("Video check", False, str(e)[:160])
    else:
        add("Video file", False, "Video file nahi mili")

    # ---------------- thumbnail
    tp = getattr(job, "thumb_file", None)
    if tp and tp.exists() and tp.stat().st_size > 5000:
        try:
            info = _ffmpeg_info(tp)
            m = re.search(r"(\d{2,5})x(\d{2,5})", info)
            got = f"{m.group(1)}x{m.group(2)}" if m else ""
            add("Thumbnail", got == "1280x720", got or "Size nahi mila")
        except Exception as e:  # noqa: BLE001
            add("Thumbnail", False, str(e)[:160])
    else:
        add("Thumbnail", False, "Thumbnail file nahi mili")

    return {"ok": all(c["ok"] for c in checks), "checks": checks, "checked_at": time.time()}
