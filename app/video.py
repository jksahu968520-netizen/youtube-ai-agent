"""Build the final video with ffmpeg: images + zoom, voiceover, word captions, thumbnail."""
import math
import os
import re
import subprocess
from pathlib import Path

import imageio_ffmpeg

from . import config

SIZES = {"short": (1080, 1920), "landscape": (1920, 1080)}
FPS = 30
AUDIO_PAD = 0.35


class VideoError(Exception):
    pass


def ffmpeg_exe() -> str:
    return imageio_ffmpeg.get_ffmpeg_exe()


def ensure_fonts_conf() -> Path:
    conf = config.DATA_DIR / "fonts.conf"
    cache = config.DATA_DIR / ".fc-cache"
    cache.mkdir(parents=True, exist_ok=True)
    conf.write_text(
        f"""<?xml version="1.0"?>
<!DOCTYPE fontconfig SYSTEM "fonts.dtd">
<fontconfig>
  <dir>{config.FONTS_DIR}</dir>
  <cachedir>{cache}</cachedir>
  <match target="pattern"><test qual="any" name="family"><string>sans-serif</string></test><edit name="family" mode="assign" binding="strong"><string>Noto Sans Devanagari</string></edit></match>
</fontconfig>
""",
        encoding="utf-8",
    )
    return conf


def _run(args: list[str], env: dict | None = None, timeout: int = 900, cwd: Path | None = None) -> None:
    cmd = [ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y", *args]
    proc = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=timeout,
                          cwd=str(cwd) if cwd else None)
    if proc.returncode != 0:
        raise VideoError("ffmpeg fail hua: " + (proc.stderr or "")[-400:])


def audio_duration(path: Path) -> float:
    """Duration in seconds, read from ffmpeg output (no ffprobe needed)."""
    proc = subprocess.run(
        [ffmpeg_exe(), "-hide_banner", "-i", str(path)],
        capture_output=True, text=True,
    )
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", proc.stderr or "")
    if not m:
        raise VideoError(f"Duration nahi mila: {path.name}")
    h, mi, s = int(m.group(1)), int(m.group(2)), float(m.group(3))
    return h * 3600 + mi * 60 + s


def _ass_time(t: float) -> str:
    t = max(0.0, t)
    h = int(t // 3600)
    m = int((t % 3600) // 60)
    s = t % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def _ass_text(s: str) -> str:
    # strip emojis and other symbols that captions cannot draw
    s = re.sub(r"[^\w\s\u0900-\u097F\u200C\u200D.,!?;:'\"()\-/%+&@]", "", str(s or ""))
    s = s.replace("\\", "/").replace("{", "(").replace("}", ")")
    s = s.replace("\r", " ").replace("\n", " ")
    return re.sub(r"\s+", " ", s).strip()


def _style_block(w: int, h: int, short: bool) -> str:
    if short:
        cap_size, cap_outline, cap_mv = 74, 9, 520
        title_size, title_outline, title_mv = 48, 6, 215
        margin = 64
    else:
        cap_size, cap_outline, cap_mv = 62, 5, 92
        title_size, title_outline, title_mv = 58, 5, 68
        margin = 80
    return f"""[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 0
ScaledBorderAndShadow: yes
YCbCr Matrix: TV.709

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,Noto Sans Devanagari,{cap_size},&H00FFFFFF,&H00FFFFFF,&H00141414,&H80000000,-1,0,0,0,100,100,0,0,3,{cap_outline},0,2,{margin},{margin},{cap_mv},1
Style: Title,Noto Sans Devanagari,{title_size},&H0000E1FF,&H00FFFFFF,&H00141414,&H80000000,-1,0,0,0,100,100,0,0,1,{title_outline},2,8,60,60,{title_mv},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def _fallback_words(text: str, dur: float) -> list[dict]:
    """Agar word timings na milein to words ko duration par barabar baant do."""
    words = [w for w in re.split(r"\s+", _ass_text(text)) if w][:60]
    if not words:
        return []
    weights = [max(2, len(w)) for w in words]
    total = sum(weights)
    avail = max(0.8, dur - 0.45)
    out = []
    t = 0.12
    for w, wt in zip(words, weights):
        span = avail * wt / total
        out.append({"text": w, "start": round(t, 3), "end": round(t + span, 3)})
        t += span
    return out


def _chunk_words(words: list[dict], max_words: int, max_chars: int) -> list[list[dict]]:
    chunks: list[list[dict]] = []
    cur: list[dict] = []
    cur_len = 0
    for w in words:
        t = str(w.get("text") or "").strip()
        if not t:
            continue
        add_len = len(t) + (1 if cur else 0)
        if cur and (len(cur) >= max_words or cur_len + add_len > max_chars):
            chunks.append(cur)
            cur = []
            cur_len = 0
            add_len = len(t)
        cur.append(w)
        cur_len += add_len
    if cur:
        chunks.append(cur)
    return chunks


def _caption_events(script: dict, durations: list[float], scene_timings, short: bool):
    max_words = 4 if short else 5
    max_chars = 20 if short else 32
    t0 = 0.0
    for i, (scene, dur) in enumerate(zip(script["scenes"], durations)):
        raw = scene_timings[i] if scene_timings and i < len(scene_timings) else None
        words = raw if raw else _fallback_words(scene.get("text", ""), dur)
        chunks = _chunk_words(words, max_words, max_chars)
        for ci, chunk in enumerate(chunks):
            text = _ass_text(" ".join(str(w.get("text") or "") for w in chunk))
            if not text:
                continue
            start = max(t0, t0 + float(chunk[0].get("start", 0)) - 0.04)
            if ci + 1 < len(chunks):
                end = t0 + float(chunks[ci + 1][0].get("start", 0)) - 0.03
                end = max(end, start + 0.22)
            else:
                end = t0 + dur - 0.04
            end = min(end, t0 + dur)
            if end - start < 0.18:
                end = min(t0 + dur, start + 0.18)
            if end > start:
                yield start, end, text
        t0 += dur


def build_ass(script: dict, durations: list[float], out_path: Path, short: bool, w: int, h: int,
              scene_timings=None) -> None:
    total = sum(durations)
    lines = [_style_block(w, h, short)]
    title = _ass_text(script.get("title") or script.get("topic") or "")
    if title:
        lines.append(
            f"Dialogue: 1,{_ass_time(0)},{_ass_time(min(3.6, total))},Title,,0,0,0,,{{\\fad(200,300)}}{title}"
        )
    for start, end, text in _caption_events(script, durations, scene_timings, short):
        lines.append(
            f"Dialogue: 0,{_ass_time(start)},{_ass_time(end)},Cap,,0,0,0,,{{\\fad(45,45)}}{text}"
        )
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def trim_voice(src: Path, dst: Path, threshold_db: float = -42.0, lead_keep: float = 0.05,
               tail_keep: float = 0.10) -> float:
    """Voice ke shuru/ant ki khamosh extra silence kaato (ruk-ruk kar awaaz na lage).

    Returns how many seconds were removed from the start, so caption timings can be shifted.
    """
    thr = f"{threshold_db:.0f}dB"
    proc = subprocess.run(
        [ffmpeg_exe(), "-hide_banner", "-nostats", "-i", str(src),
         "-af", f"silencedetect=noise={thr}:d=0.12", "-f", "null", "-"],
        capture_output=True, text=True, timeout=120,
    )
    err = proc.stderr or ""
    lead = 0.0
    m = re.search(r"silence_start:\s*(-?\d+(?:\.\d+)?)", err)
    if m and float(m.group(1)) <= 0.05:
        e = re.search(r"silence_end:\s*(\d+(?:\.\d+)?)", err)
        if e:
            lead = float(e.group(1))
    af = (
        f"silenceremove=start_periods=1:start_duration=0:start_threshold={thr}:start_silence={lead_keep},"
        f"areverse,silenceremove=start_periods=1:start_duration=0:start_threshold={thr}:start_silence={tail_keep},areverse"
    )
    _run(["-i", str(src), "-af", af, "-c:a", "pcm_s16le", "-ar", "48000", "-ac", "1", str(dst)])
    return max(0.0, lead - lead_keep)


def _scene_clip(image: Path, voice: Path, out_path: Path, dur: float, w: int, h: int, zoom_in: bool) -> None:
    frames = max(1, int(math.ceil(dur * FPS)))
    big_w, big_h = w * 2, h * 2
    if zoom_in:
        z = f"'min(1.0+0.11*on/{frames},1.11)'"
    else:
        z = f"'max(1.11-0.11*on/{frames},1.0)'"
    vf = (
        f"[0:v]crop=iw:trunc(ih*0.9/2)*2:0:0,"
        f"scale={big_w}:{big_h}:force_original_aspect_ratio=increase,"
        f"crop={big_w}:{big_h},"
        f"zoompan=z={z}:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={w}x{h}:fps={FPS},"
        f"format=yuv420p[v];"
        f"[1:a]aresample=48000,apad=pad_dur={AUDIO_PAD}[a]"
    )
    _run([
        "-i", str(image), "-i", str(voice),
        "-filter_complex", vf,
        "-map", "[v]", "-map", "[a]",
        "-t", f"{dur:.3f}",
        "-r", str(FPS),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2",
        str(out_path),
    ])


def build_thumbnail(src_image: Path, thumb_text: str, out_path: Path, job_dir: Path) -> None:
    """1280x720 thumbnail: cropped image + big bold Hindi/English text overlay."""
    text = _ass_text(thumb_text)[:60]
    ass_text = f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1280
PlayResY: 720
WrapStyle: 0
ScaledBorderAndShadow: yes
YCbCr Matrix: TV.709

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Thumb,Noto Sans Devanagari,{84 if len(text) > 24 else 96},&H0000E5FF,&H00FFFFFF,&H00101010,&H99000000,-1,0,0,0,100,100,0,0,1,11,4,2,48,48,40,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:00.00,0:00:05.00,Thumb,,0,0,0,,{{\\fad(0,0)}}{text}
"""
    ass = job_dir / "thumb.ass"
    ass.write_text(ass_text, encoding="utf-8")
    fonts_conf = ensure_fonts_conf()
    env = dict(os.environ)
    env["FONTCONFIG_FILE"] = str(fonts_conf)
    # Portrait image me face upar hota hai, isliye crop ko thoda upar rakhte hain.
    crop = "scale=1280:720:force_original_aspect_ratio=increase,crop=1280:720:(iw-1280)/2:(ih-720)*0.30"
    vf = (
        "crop=iw:trunc(ih*0.9/2)*2:0:0,"
        f"{crop},"
        f"ass={ass.name}:fontsdir={config.FONTS_DIR}"
    )
    try:
        _run(["-i", str(src_image), "-vf", vf, "-frames:v", "1", "-q:v", "3", out_path.name],
             env=env, cwd=job_dir)
    except Exception:
        # Text overlay fail ho to bhi thumbnail ban jaye
        _run([
            "-i", str(src_image),
            "-vf", "crop=iw:trunc(ih*0.9/2)*2:0:0," + crop,
            "-frames:v", "1", "-q:v", "3", str(out_path),
        ])


def build_video(job_dir: Path, script: dict, images: list[Path], voices: list[Path],
                audio_durs: list[float], fmt: str, progress=None,
                scene_timings=None) -> tuple[Path, Path]:
    """Make <job_dir>/video.mp4 and <job_dir>/thumbnail.jpg. Returns (video, thumbnail)."""
    short = fmt != "landscape"
    w, h = SIZES["short" if short else "landscape"]

    def report(p: float, msg: str):
        if progress:
            progress(p, msg)

    # 1) one clip per scene
    durations = []
    clips = []
    total = len(script["scenes"])
    for i, (img, voice, adur) in enumerate(zip(images, voices, audio_durs)):
        dur = max(2.5, adur + AUDIO_PAD)
        durations.append(dur)
        clip = job_dir / f"scene_{i}.mp4"
        report(0.05 + 0.55 * (i / total), f"Drishya {i + 1}/{total} ka video ban raha hai...")
        _scene_clip(img, voice, clip, dur, w, h, zoom_in=(i % 2 == 0))
        clips.append(clip)

    # 2) concat clips
    report(0.62, "Drishya jode ja rahe hain...")
    list_file = job_dir / "clips.txt"
    list_file.write_text("".join(f"file '{c.name}'\n" for c in clips), encoding="utf-8")
    base = job_dir / "base.mp4"
    _run(["-f", "concat", "-safe", "0", "-i", list_file.name, "-c", "copy", base.name], cwd=job_dir)

    # 3) word-by-word captions + title
    report(0.72, "Captions aur title lag rahe hain...")
    ass = job_dir / "subs.ass"
    build_ass(script, durations, ass, short, w, h, scene_timings=scene_timings)
    fonts_conf = ensure_fonts_conf()
    env = dict(os.environ)
    env["FONTCONFIG_FILE"] = str(fonts_conf)
    video_path = job_dir / "video.mp4"
    _run(
        ["-i", base.name, "-vf", f"ass={ass.name}:fontsdir={config.FONTS_DIR}", "-c:v", "libx264", "-preset", "medium", "-crf", "21",
         "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart", video_path.name],
        env=env, cwd=job_dir,
    )

    # 4) thumbnail from the first image + big text
    report(0.92, "Thumbnail ban raha hai...")
    thumb = job_dir / "thumbnail.jpg"
    thumb_text = str(script.get("thumb_text") or "").strip()
    if not thumb_text:
        thumb_text = " ".join(str(script.get("title") or "").split()[:3])
    build_thumbnail(images[0], thumb_text, thumb, job_dir)

    for c in clips:
        c.unlink(missing_ok=True)
    base.unlink(missing_ok=True)
    list_file.unlink(missing_ok=True)
    report(1.0, "Video taiyar!")
    return video_path, thumb
