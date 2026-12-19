"""Free AI script writer.

Providers, in order: Gemini (free key), Groq (free key), OpenRouter (free key),
then keyless free gateways: Kilo AI Gateway, OVHcloud AI Endpoints, Pollinations.
All of them cost nothing; keys are optional and only make it faster and steadier.
"""
import json
import os
import re
import time

import requests

POLLINATIONS_URL = "https://text.pollinations.ai/openai"
KILO_URL = "https://ai-gateway.kilo.ai/api/v1/chat/completions"
KILO_MODELS = ["kilo-auto/free", "nvidia/nemotron-3-ultra-550b-a55b:free", "upstage/solar-mini-4-5-free"]
OVH_URL = "https://oai.endpoints.kepler.ai.cloud.ovh.net/v1/chat/completions"
OVH_MODELS = ["Qwen3.8-27B", "Qwen3.6-27B", "gpt-oss-120b"]


class AIError(Exception):
    pass


def _retry_after(resp, default=45) -> int:
    h = resp.headers.get("Retry-After")
    if h:
        try:
            return max(1, int(float(h)))
        except ValueError:
            pass
    m = re.search(r"(?:retry after|wait)\s+(\d+)\s*(?:s|sec|second)", resp.text or "", re.I)
    if m:
        return max(1, int(m.group(1)))
    return default


# ---------------------------------------------------------------- providers
def _gemini(prompt: str) -> str:
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        raise AIError("GEMINI_API_KEY nahi hai")
    candidates = []
    for m in (os.environ.get("GEMINI_MODEL", "").strip(), "gemini-3.8-flash", "gemini-2.5-flash",
              "gemini-3.5-flash-lite", "gemini-2.5-flash-lite"):
        if m and m not in candidates:
            candidates.append(m)
    last = ""
    for model in candidates:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        r = requests.post(
            url, params={"key": key},
            json={
                "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": 0.85, "responseMimeType": "application/json"},
            },
            timeout=150,
        )
        if r.status_code == 200:
            try:
                return r.json()["candidates"][0]["content"]["parts"][0]["text"]
            except Exception:
                last = "Gemini ka jawab samajh nahi aaya"
                continue
        if r.status_code == 404:
            last = f"{model} available nahi hai"
            continue
        last = f"HTTP {r.status_code}: {r.text[:160]}"
        break
    raise AIError(last or "Gemini fail hua")


def _openai_compatible(url: str, model: str, prompt: str, key: str = "", extra_headers=None,
                       json_mode: bool = False, timeout: int = 150) -> str:
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    if extra_headers:
        headers.update(extra_headers)
    body = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.85,
    }
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    r = requests.post(url, headers=headers, json=body, timeout=timeout)
    if r.status_code != 200:
        raise AIError(f"HTTP {r.status_code}: {r.text[:160]}")
    msg = r.json()["choices"][0]["message"]
    return msg.get("content") or ""


def _groq(prompt: str) -> str:
    return _openai_compatible(
        "https://api.groq.com/openai/v1/chat/completions",
        os.environ.get("GROQ_MODEL", "openai/gpt-oss-120b").strip(), prompt,
        key=os.environ.get("GROQ_API_KEY", "").strip(), json_mode=True,
    )


def _openrouter(prompt: str) -> str:
    return _openai_compatible(
        "https://openrouter.ai/api/v1/chat/completions",
        os.environ.get("OPENROUTER_MODEL", "openrouter/free").strip(), prompt,
        key=os.environ.get("OPENROUTER_API_KEY", "").strip(),
        extra_headers={"X-Title": "YouTube AI Agent"}, json_mode=True,
    )


def _kilo(prompt: str) -> str:
    """Keyless free gateway: 200 requests per hour per IP."""
    errors = []
    models = list(KILO_MODELS)
    env_model = os.environ.get("KILO_MODEL", "").strip()
    if env_model and env_model not in models:
        models.insert(0, env_model)
    for model in models:
        try:
            return _openai_compatible(KILO_URL, model, prompt, timeout=120)
        except Exception as e:  # noqa: BLE001
            errors.append(f"{model}: {e}")
    raise AIError(" | ".join(errors)[:300])


def _ovh(prompt: str) -> str:
    """Keyless free OVHcloud endpoint: 2 requests per minute per IP and model."""
    errors = []
    models = list(OVH_MODELS)
    env_model = os.environ.get("OVH_MODEL", "").strip()
    if env_model and env_model not in models:
        models.insert(0, env_model)
    for model in models:
        for attempt in range(2):
            try:
                return _openai_compatible(OVH_URL, model, prompt, timeout=120)
            except Exception as e:  # noqa: BLE001
                errors.append(f"{model}: {e}")
                if "429" in str(e):
                    time.sleep(22)
                    continue
                break
    raise AIError(" | ".join(errors)[:300])


def _pollinations(prompt: str) -> str:
    last = ""
    for attempt in range(6):
        try:
            r = requests.post(
                POLLINATIONS_URL,
                json={"model": "openai", "messages": [{"role": "user", "content": prompt}], "private": True},
                timeout=150,
            )
        except requests.RequestException as e:
            last = str(e)
            time.sleep(4 + attempt * 2)
            continue
        if r.status_code == 200:
            try:
                return r.json()["choices"][0]["message"]["content"]
            except Exception:
                last = "jawab ka format galat tha"
                time.sleep(3)
                continue
        if r.status_code == 402:
            time.sleep(min(_retry_after(r) + 2, 120))
            last = "free limit (45 sec ka intezaar)"
            continue
        if r.status_code == 400 and "invalid model" in r.text.lower():
            raise AIError("Pollinations ka free model abhi kaam nahi kar raha")
        if r.status_code in (429, 500, 502, 503, 504):
            time.sleep(5 * (attempt + 1))
            last = f"HTTP {r.status_code}"
            continue
        raise AIError(f"HTTP {r.status_code}: {r.text[:160]}")
    raise AIError(last or "Pollinations fail hua")


# ---------------------------------------------------------------- prompt
LANG_NAMES = {"hindi": "Hindi (Devanagari script)", "english": "English"}


def _build_prompt(topic: str | None, settings: dict, guidance: str = "", avoid_titles: list[str] | None = None) -> str:
    lang = settings.get("language", "hindi")
    lang_name = LANG_NAMES.get(lang, "English")
    n = max(3, min(10, int(settings.get("scene_count", 5) or 5)))
    fmt = settings.get("format", "short")
    niche = (settings.get("niche") or "general").strip()
    if fmt == "short":
        words = "15 to 20" if lang == "hindi" else "13 to 18"
        kind = f"YouTube Shorts video (vertical, about {n * 7} seconds, fast and punchy)"
    else:
        words = "18 to 24" if lang == "hindi" else "15 to 20"
        kind = f"normal YouTube video (landscape, about {n * 9} seconds, clear and friendly)"
    topic_line = (
        f"Topic: {topic.strip()}"
        if topic and topic.strip()
        else "Topic: choose one fresh, high-curiosity, specific topic of your own for this channel."
    )
    extra = ""
    if guidance and guidance.strip():
        extra += f"\nChannel strategy for this video:\n{guidance.strip()}\n"
    if avoid_titles:
        extra += "\nDo NOT repeat or closely copy these recent videos:\n" + "\n".join("- " + t[:100] for t in avoid_titles[:10]) + "\n"
    return f"""You are a senior YouTube scriptwriter and retention editor for a channel about: {niche}.
Your job is to write an ORIGINAL, human-sounding script that keeps a viewer watching from the first second to the last. The viewer must feel a real person is telling them something worth their time, not a robot reading a template.

Write a script for a {kind}.
Language for the title, description, narration and thumbnail text: {lang_name}.
{topic_line}
{extra}
Story rules:
- Scene 1 (first 3 seconds) must be a strong hook: a surprising fact, a bold question, or a mini cliffhanger. Never start with a slow greeting like "Namaste dosto" or "Aaj hum baat karenge".
- Open a curiosity loop early and close it at the end. Every line should make the viewer want the next line.
- Give ONE specific, original insight, example or mini-story with a concrete detail. No generic filler, no repeated idea, no lists of cliches, no fake quotes and no fake statistics. If you tell a mini-story, present it as a lesson or illustration, not as a real news event or a real named person.
- Write like a real Indian storyteller talking to a friend: simple everyday words, short natural sentences, warm and confident tone. Vary the sentence length.
- Scene text is ONLY spoken {lang_name}. If language is Hindi, write in Devanagari; common words like YouTube or subscribe may stay in English. No emojis, no stage directions, no speaker names, no brackets, no ellipses (...), no dashes, no markdown, no line breaks inside a scene.
- Every scene's narration must be {words} words. Every sentence must have at least 4 words. Never write one- or two-word lines.
- Last scene: a natural call to action, asking the viewer to subscribe and follow for more. Do not beg and do not use the same wording every time.
- "image_prompt": an English prompt for an AI image generator. Describe ONE clear visual that matches the narration, with Indian people and Indian settings when suitable. Keep the SAME visual style across all scenes. If the script has a main character, describe the SAME person (same age, face, hair and clothes) in every image_prompt so the scenes look like one story. No text, words, letters, logos or watermarks in the image.
- "title": a catchy YouTube title in {lang_name}, 45 to 78 characters, specific and honest, creates curiosity and promises a clear benefit. No fake claims, no ALL CAPS, no emoji, no hashtags, no quotes around it.
- "thumb_text": 2 to 4 words in {lang_name}: the single most curiosity-making phrase for big thumbnail text. No punctuation, no hashtags.
- "description": 2 to 3 natural sentences in {lang_name}, then 4 to 6 relevant hashtags on a new line.
- "tags": 10 to 14 tags, a mix of {lang_name} and English.
- Exactly {n} scenes.
- Originality: this script must be your own fresh creation, not copied from anywhere and not a generic mass-produced template. Do not mention AI, bots or prompts anywhere.

Return ONLY valid JSON with this shape:
{{"topic": "...", "title": "...", "thumb_text": "...", "description": "...", "tags": ["..."], "scenes": [{{"text": "...", "image_prompt": "..."}}]}}"""


# ---------------------------------------------------------------- parsing
def _extract_json(text: str):
    if not text:
        return None
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*", "", t)
    t = re.sub(r"\s*```$", "", t)
    a, b = t.find("{"), t.rfind("}")
    if a == -1 or b == -1 or b <= a:
        return None
    blob = t[a:b + 1]
    try:
        return json.loads(blob)
    except Exception:
        blob = blob.replace("“", '"').replace("”", '"').replace("’", "'")
        blob = re.sub(r",\s*([}\]])", r"\1", blob)
        try:
            return json.loads(blob)
        except Exception:
            return None


EMOJI_RE = re.compile(r"[\U0001F000-\U0001FFFF\u2600-\u27BF\uFE0F\u200D\u2190-\u21FF\u2B00-\u2BFF]")


def _clean_text(s: str) -> str:
    """Natural, TTS-friendly narration: no ellipses, dashes, markdown or emojis."""
    s = str(s or "")
    s = EMOJI_RE.sub("", s)
    s = s.replace("…", ". ").replace("...", ". ")
    s = re.sub(r"\s*[—–]+\s*", ", ", s)
    s = re.sub(r"[`*_#>|]+", "", s)
    s = re.sub(r"\s*\n+\s*", " ", s)
    s = re.sub(r"\s+([,.!?;:])", r"\1", s)
    s = re.sub(r"([,.!?;:])(?=[^\s\d])", r"\1 ", s)
    s = re.sub(r"\s{2,}", " ", s)
    return s.strip()


def _clean_plain(s: str) -> str:
    s = EMOJI_RE.sub("", str(s or ""))
    s = s.replace("\u201c", "").replace("\u201d", "").replace('"', "").replace("'", "")
    s = re.sub(r"[`*_#|]+", "", s)
    return re.sub(r"\s+", " ", s).strip()


def _clean_scenes(data: dict, n: int) -> list[dict]:
    raw = data.get("scenes")
    scenes = []
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, str):
                item = {"text": item, "image_prompt": ""}
            if not isinstance(item, dict):
                continue
            text = _clean_text(item.get("text") or item.get("narration") or "")
            img = str(item.get("image_prompt") or item.get("image") or "").strip()
            if not text:
                continue
            if not img:
                img = "cinematic illustration of the idea: " + text[:120]
            scenes.append({"text": text, "image_prompt": img})
    return scenes[:n]


def _normalize(data: dict, topic: str | None, n: int) -> dict | None:
    scenes = _clean_scenes(data, n)
    if len(scenes) < 3:
        return None
    title = _clean_plain(data.get("title") or "")[:95].strip(" .,-:;")
    if not title:
        title = scenes[0]["text"][:70]
    thumb = _clean_plain(data.get("thumb_text") or data.get("thumbnail_text") or "")
    thumb = re.sub(r"[.,!?;:\-\"()\[\]{}]", "", thumb)
    tw = thumb.split()[:5]
    thumb = " ".join(tw)[:32].strip()
    if not thumb:
        thumb = " ".join(title.split()[:3])
    desc = str(data.get("description") or "").strip()
    tags = data.get("tags") or []
    if isinstance(tags, str):
        tags = [t.strip() for t in tags.split(",")]
    seen = set()
    clean_tags = []
    for t in tags:
        t = _clean_plain(t).lstrip("#").strip()
        k = t.lower()
        if t and k not in seen:
            seen.add(k)
            clean_tags.append(t)
    clean_tags = clean_tags[:14]
    return {
        "topic": topic.strip() if topic and topic.strip() else str(data.get("topic") or title).strip(),
        "title": title,
        "thumb_text": thumb,
        "description": desc[:4900],
        "tags": clean_tags,
        "scenes": scenes,
    }


def generate_script(topic: str | None, settings: dict, guidance: str = "",
                    avoid_titles: list[str] | None = None) -> dict:
    n = max(3, min(10, int(settings.get("scene_count", 5) or 5)))
    prompt = _build_prompt(topic, settings, guidance=guidance, avoid_titles=avoid_titles)
    providers = []
    if os.environ.get("GEMINI_API_KEY", "").strip():
        providers.append(("Gemini", _gemini))
    if os.environ.get("GROQ_API_KEY", "").strip():
        providers.append(("Groq", _groq))
    if os.environ.get("OPENROUTER_API_KEY", "").strip():
        providers.append(("OpenRouter", _openrouter))
    providers.append(("Kilo free gateway", _kilo))
    providers.append(("OVHcloud free", _ovh))
    providers.append(("Pollinations free", _pollinations))

    errors = []
    for name, fn in providers:
        try:
            raw = fn(prompt)
            data = _extract_json(raw)
            if not isinstance(data, dict):
                errors.append(f"{name}: JSON samajh nahi aaya")
                continue
            script = _normalize(data, topic, n)
            if script:
                script["provider"] = name
                return script
            errors.append(f"{name}: scenes khali the")
        except Exception as e:  # noqa: BLE001
            errors.append(f"{name}: {e}")
    raise AIError("Script nahi ban payi. " + " | ".join(errors))
