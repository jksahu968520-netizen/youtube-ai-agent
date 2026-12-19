"""Free images (Pollinations) and free voiceover (edge-tts)."""
import asyncio
import re
import time
import urllib.parse
from pathlib import Path

import requests

IMAGE_URL = "https://image.pollinations.ai/prompt/"

# Har video me ek hi visual style rahe, isliye ye style har image prompt ke saath judta hai.
IMAGE_STYLE = (
    "cinematic photorealistic digital painting, Indian setting, warm golden hour light with teal shadows, "
    "shallow depth of field, rich colors, 35mm film look, highly detailed"
)

# Awaaz ko thoda tez aur natural rakhne ke liye voice-wise settings.
VOICE_STYLE = {
    "hi-IN-SwaraNeural": {"rate": "+8%", "pitch": "-2Hz"},
    "hi-IN-MadhurNeural": {"rate": "+8%", "pitch": "-3Hz"},
    "en-IN-NeerjaNeural": {"rate": "+7%", "pitch": "-1Hz"},
    "en-IN-PrabhatNeural": {"rate": "+7%", "pitch": "-2Hz"},
    "en-US-AriaNeural": {"rate": "+6%", "pitch": "+0Hz"},
    "en-US-GuyNeural": {"rate": "+6%", "pitch": "-1Hz"},
}


class MediaError(Exception):
    pass


def _retry_after(resp, default=45) -> int:
    h = resp.headers.get("Retry-After")
    if h:
        try:
            return max(1, int(float(h)))
        except ValueError:
            pass
    m = re.search(r"(?:retry after|wait)\s+(\d+)", resp.text or "", re.I)
    if m:
        return max(1, int(m.group(1)))
    return default


def generate_image(prompt: str, out_path: Path, width: int, height: int, seed: int | None = None) -> None:
    """Create one image with the free, keyless Pollinations image API."""
    full = (
        prompt.strip()
        + ", "
        + IMAGE_STYLE
        + ", no text, no words, no letters, no logo, no watermark"
    )
    params = {"width": str(width), "height": str(height), "nologo": "true", "model": "sana"}
    if seed is not None:
        params["seed"] = str(seed)
    url = IMAGE_URL + urllib.parse.quote(full, safe="") + "?" + urllib.parse.urlencode(params)

    last = ""
    for attempt in range(10):
        try:
            r = requests.get(url, timeout=150)
        except requests.RequestException as e:
            last = str(e)
            time.sleep(4)
            continue
        ctype = r.headers.get("content-type", "")
        if r.status_code == 200 and ctype.startswith("image") and len(r.content) > 4000:
            out_path.write_bytes(r.content)
            return
        if r.status_code == 402:
            time.sleep(min(_retry_after(r) + 2, 90))
            last = "free limit ka intezaar"
            continue
        if r.status_code in (200, 429, 500, 502, 503, 504):
            time.sleep(5 + attempt * 3)
            last = f"HTTP {r.status_code}"
            continue
        raise MediaError(f"Image API error: HTTP {r.status_code} {r.text[:120]}")
    raise MediaError(f"Image nahi ban payi ({last})")


async def _edge_collect(text: str, voice: str, out_path: str, rate: str, pitch: str):
    """Save MP3 and return (word timings, bytes written).

    WordBoundary events give the exact time of every spoken word, so captions
    can follow the voice word by word instead of showing one static block.
    """
    import edge_tts

    comm = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch, boundary="WordBoundary")
    words: list[dict] = []
    size = 0
    with open(out_path, "wb") as f:
        async for ch in comm.stream():
            if ch["type"] == "audio":
                data = ch.get("data") or b""
                if data:
                    f.write(data)
                    size += len(data)
            elif ch["type"] == "WordBoundary":
                t = str(ch.get("text") or "").strip()
                if not t:
                    continue
                off = float(ch.get("offset", 0)) / 1e7
                dur = float(ch.get("duration", 0)) / 1e7
                words.append({"text": t, "start": round(off, 3), "end": round(off + dur, 3)})
    return words, size


def generate_voice(text: str, voice: str, out_path: Path, retries: int = 3) -> list[dict]:
    """Create the voiceover MP3 with the free Microsoft Edge neural voices.

    Returns word timings: [{"text", "start", "end"}, ...] in seconds.
    """
    text = " ".join(text.split())
    if not text:
        raise MediaError("Voiceover ke liye text khali hai")
    style = VOICE_STYLE.get(voice, {"rate": "+6%", "pitch": "+0Hz"})
    last = ""
    for _ in range(retries):
        try:
            words, size = asyncio.run(_edge_collect(text, voice, str(out_path), style["rate"], style["pitch"]))
            if size > 1500 and out_path.exists():
                return words
            last = "file khali hai"
        except Exception as e:  # noqa: BLE001
            last = str(e)
        time.sleep(2)
    raise MediaError(f"Awaaz nahi ban payi: {last}")
