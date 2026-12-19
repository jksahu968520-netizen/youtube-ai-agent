"""Headless Auto Pilot: GitHub Actions (ya cron) ke liye.

Server ke bina ek cycle chalata hai:
- stats refresh karta hai (views/analytics)
- ready video ka quality check karke upload karta hai
- schedule ke hisaab se ek nayi video banata hai, aur uske upload tak wait karta hai

Ek run me zyada se zyada ek video. Data save `scripts/save_data.sh` karta hai.
"""
import argparse
import json
import os
import shutil
import sys
import time

from . import autopilot, config, jobs, youtube

POLL_SECONDS = 5
KEEP_JOB_FOLDERS = 30
KEEP_FILES = {"job.json", "script.json", "thumbnail.jpg"}


def setup_auth() -> bool:
    """GitHub secret YOUTUBE_AUTH se login (aur pehli baar settings) lagao."""
    raw = os.environ.get("YOUTUBE_AUTH", "").strip()
    if raw:
        try:
            data = json.loads(raw)
        except Exception:
            print("YOUTUBE_AUTH secret galat hai. Panel se 'GitHub ke liye setup copy karo' phir se copy karo.")
            return False
        cid = str(data.get("client_id") or "").strip()
        sec = str(data.get("client_secret") or "").strip()
        if cid:
            os.environ["YOUTUBE_CLIENT_ID"] = cid
        if sec:
            os.environ["YOUTUBE_CLIENT_SECRET"] = sec
        tok = data.get("token")
        if isinstance(tok, dict) and (tok.get("refresh_token") or tok.get("access_token")):
            if not youtube.is_connected():
                youtube._save_token(tok)
        s = data.get("settings")
        if isinstance(s, dict) and s and not config.SETTINGS_FILE.exists():
            config.save_settings(s)
    return youtube.is_connected()


def _active() -> bool:
    for j in jobs.list_jobs():
        if j.get("auto") and (j.get("status") in jobs.RUNNING or j.get("upload_status") == "uploading"):
            return True
    return False


def run_cycle(max_minutes: float) -> dict:
    """Ek tick karo; agar video bani ya upload hui to khatam hone tak wait karo."""
    deadline = time.time() + max_minutes * 60
    t0 = time.time()
    worked = False
    while time.time() < deadline:
        if _active():
            worked = True
            time.sleep(POLL_SECONDS)
            continue
        # Koi kaam chal nahi raha: tick karo. Tick se nayi video shuru ho,
        # ya ready video upload ho, to uske khatam hone tak wait karo.
        before = {j["id"] for j in jobs.list_jobs()}
        autopilot._tick_once()
        after = jobs.list_jobs()
        new = [j for j in after if j["id"] not in before and j.get("auto")]
        if new or _active():
            worked = True
            time.sleep(POLL_SECONDS)
            continue
        break
    return {"worked": worked, "seconds": round(time.time() - t0, 1)}


def prune_jobs(keep: int = KEEP_JOB_FOLDERS) -> None:
    """Data chhota rakho: purani jobs hatao, upload/pass-fail ho chuki jobs ki badi files hatao."""
    if not config.JOBS_DIR.exists():
        return
    items = []
    for d in config.JOBS_DIR.iterdir():
        if not d.is_dir():
            continue
        try:
            data = json.loads((d / "job.json").read_text(encoding="utf-8"))
        except Exception:
            shutil.rmtree(d, ignore_errors=True)
            continue
        items.append((float(data.get("created_at") or 0), d, data))
    items.sort(key=lambda x: x[0], reverse=True)
    for i, (_, d, data) in enumerate(items):
        if i >= keep:
            shutil.rmtree(d, ignore_errors=True)
            continue
        done = (
            data.get("upload_status") == "done"
            or data.get("status") == "failed"
            or (data.get("status") == "ready" and not (data.get("quality") or {}).get("ok"))
        )
        if not done:
            continue
        for f in d.iterdir():
            if f.is_file() and f.name not in KEEP_FILES:
                try:
                    f.unlink()
                except OSError:
                    pass


def print_summary() -> list[str]:
    state = autopilot._read_state()
    settings = config.get_settings()
    lines = []
    uploads = state.get("uploads") or []
    top = autopilot._top_upload(uploads)
    lines.append(
        f"Auto mode: {'ON' if settings.get('auto_mode') else 'OFF'} | "
        f"Auto upload: {'ON' if settings.get('auto_upload') else 'OFF'} | "
        f"Roz videos: {settings.get('posts_per_day')}"
    )
    lines.append(f"Total uploads: {len(uploads)}")
    if top:
        lines.append(f"Top video: {str(top.get('title', ''))[:70]} ({int(top.get('views', 0) or 0)} views)")
    if state.get("paused_reason"):
        lines.append("Paused: " + str(state.get("paused_reason"))[:160])
    if not settings.get("auto_mode"):
        lines.append("Dhyan do: panel me Auto mode ON karo, tabhi cloud nayi videos banayega.")
    for item in (state.get("log") or [])[:6]:
        lines.append("- " + str(item.get("msg", ""))[:180])
    for line in lines:
        print(line)
    summary_file = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_file:
        try:
            with open(summary_file, "a", encoding="utf-8") as f:
                f.write("### Auto Pilot\n\n")
                for line in lines:
                    f.write(f"- {line}\n")
        except Exception:
            pass
    return lines


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Headless Auto Pilot runner")
    ap.add_argument("--setup", action="store_true", help="Secret se YouTube login aur settings lagao")
    ap.add_argument("--max-minutes", type=float, default=35.0)
    args = ap.parse_args(argv)

    connected = setup_auth()
    if args.setup:
        print("YouTube login lag gaya." if connected else "YouTube login nahi mila. GitHub secret YOUTUBE_AUTH check karo.")
        return 0 if connected else 2

    if not connected:
        print("YouTube connected nahi hai. GitHub secret YOUTUBE_AUTH me panel ka setup paste karo.")
        return 2

    try:
        res = run_cycle(args.max_minutes)
    finally:
        prune_jobs()
    print(f"Cycle khatam: {res['seconds']}s, kaam hua: {res['worked']}")
    print_summary()
    return 0


if __name__ == "__main__":
    sys.exit(main())
