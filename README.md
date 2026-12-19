# YouTube AI Agent (Auto Pilot)

Ye ek free AI agent hai jo aapki YouTube channel ke liye video banata hai, quality check karta hai, upload karta hai, aur views dekhkar agla topic chunta hai.

## Kya karta hai

1. **Script** – free AI se natural Hindi/English script likhta hai (hook, mini-story, CTA, title, thumbnail text, description, tags).
2. **Tasveerein** – har scene ke liye free AI image, har video me ek hi visual style.
3. **Awaaz** – free neural voice, thoda fast + natural; shuru/ant ki extra silence kaat kar scenes jode jaate hain taaki beech me lamba gap na aaye.
4. **Captions** – word-by-word synced captions (3–4 words ka chunk), upar title, neeche thumbnail par bada text.
5. **Quality check** – upload se pehle 12 checks: title, scenes, narration length, AI jaisi baatein, punctuation, emoji, video format, resolution, duration, lambi chuppi, thumbnail.
6. **Upload** – aapke YouTube channel par title, description, tags aur thumbnail ke saath.
7. **Auto Pilot** – upload ke baad views refresh karta hai. Jis topic par sabse zyada views aate hain, usi topic par nayi video (naya angle) banata hai; beech-beech me naya topic bhi test karta hai.

## Auto Pilot kaise chalta hai

- **Auto mode ON** + YouTube juda hone ke baad agent apne aap chalta hai.
- **Roz kitni videos** (1–5, default 3) aur **bina puche upload** ka toggle panel me hai.
- **Apne topics** box me aap apne topics de sakte ho (ek line me ek). Queue khali hone par agent khud topic chunta hai.
- Har 3 video me: 2 video sabse zyada views wale topic par, 1 video naye topic par.
- Posting time India (IST) ke hisaab se 7am–11pm; do videos ke beech `24 / roz_kitni` ghante ka gap.
- Do baar lagatar video ya upload fail ho to Auto mode apne aap band ho jata hai aur panel me reason dikhata hai.
- Panel ke **Auto Pilot** card me 3 goals ke progress bars hain: subscribers, watch hours, Shorts views.

## Server ya chat band ho to bhi chalta rahe (GitHub Actions)

Sabse simple tareeka: Auto Pilot ko GitHub par chalao. GitHub ka computer har ghante khud jagta hai,
videos banata hai, upload karta hai aur data (`autopilot-data` branch) me save karta rehta hai.
Aapka server, ye chat ya aapka computer band ho to bhi kaam chalta rehta hai. Public repo ke liye ye free hai.

1. GitHub par naya **Public** repository banao. (Private repo me free minutes kam pad sakte hain.)
2. Is folder ka code us repo me daalo (terminal me):
   ```bash
   git add -A && git commit -m "Auto Pilot"
   git branch -M main
   git remote add origin https://github.com/<aapka-naam>/<repo>.git
   git push -u origin main
   ```
3. Panel me YouTube se judo (jaisa upar likha hai).
4. Panel ke "Meri YouTube channel" card me **GitHub ke liye setup copy karo** dabao.
   (Isme Client ID, Client Secret, YouTube login aur aapki settings aati hain. Kisi ko mat dena.)
5. GitHub repo me **Settings → Secrets and variables → Actions → New repository secret**:
   naam `YOUTUBE_AUTH`, value me copy kiya hua setup paste karo.
6. Repo ke **Actions** tab me **Auto Pilot** → **Run workflow** dabao. Ek test run hone par
   `autopilot-data` branch ban jayegi aur video upload hogi. Uske baad har ghante apne aap chalega.
7. Ab local panel/server ka Auto Pilot band kar do (Auto mode OFF) ya server band kar do.
   Warna do jagah se post ho sakta hai.

Dhyan rakho:
- GitHub scheduled run kabhi 5–15 minute late ho sakta hai; isliye post ka time thoda aage-peeche ho sakta hai.
- 60 din tak repo me koi activity na ho to GitHub schedule band kar deta hai. Hamara data commit hi activity hai.
- Progress dekhne ke liye GitHub ke **Actions** tab me har run ka summary dekho (top video, uploads, log).
- Panel (local) ka data GitHub wale data se alag rehta hai; asli uploads YouTube Studio aur Actions summary me dikhengi.
- Settings ya topic queue badalni ho to panel me badlo aur step 4–5 phir karo (secret update kar do).

## YouTube se kaise judo (ek baar ka kaam)

1. [Google Cloud Console](https://console.cloud.google.com/) me project banao.
2. Us project me **YouTube Data API v3** enable karo (Library me search karo).
3. **OAuth consent screen** → External → apna Gmail **Test users** me add karo.
4. **Credentials → Create Credentials → OAuth client ID → Web application**.
   "Authorized redirect URIs" me wahi link daalo jo app ke "Meri YouTube channel" card me dikhta hai
   (jaise `https://<aapka-url>/oauth/callback`).
5. Panel me Client ID aur Client Secret daalo → Save → **YouTube se judo** dabao → apne channel wale Gmail se allow karo.
   Google "YouTube Analytics reports" ki read-only permission bhi maangega; usse watch hours padhe ja sakte hain.

> **Zaroori note:** Jab tak aapka Google Cloud project verify (audit) nahi hota, YouTube API se upload hui video
> **Private** reh sakti hai. Panel is par warning dikhata hai. Video YouTube Studio se Public kar sakte ho,
> ya Google ke "YouTube API Services audit" form me request daal do. Isi wajah se banner/description me
> **private** ki warning aati hai; upload fail nahi hota.

## Monetization ke baare me sach (zaroor padho)

- YouTube Partner Program ke liye (abhi, December 2026): **1,000 subscribers** aur in me se ek:
  **4,000 qualified public watch hours** (12 mahine me) **ya 10 million (1 crore) qualified Shorts views** (90 din me).
- **Shorts ke views 4,000 watch hours me nahi ginte.** Isliye 4,000 hours ke liye long (16:9) videos chahiye.
  Panel me "Video type → Normal (16:9)" chuno; tabhi watch hours target poora ho sakta hai.
- 1 February 2027 se naye applicants ke liye limit **8,000 watch hours ya 20 million Shorts views** ho jayegi.
- 1,000 subs + 4,000 hours, ya 1,000 subs + 1 crore Shorts views, sirf 1 mahine me aana common nahi hai.
  Koi agent views ya subscribers ki guarantee nahi de sakta. Agent ka kaam hai roz consistent, theek quality ki videos
  dena aur jo topic chal raha hai usi par aur banana.
- YouTube AI content allow karta hai, par monetization policies ke liye content **original** hona chahiye:
  mass-produced, generic ya repetitive template videos monetize nahi hote. Isliye script prompt original angle,
  ek specific insight aur alag opening maangta hai. Fake views/likes/subscribers (sub4sub, bots) bilkul mat karna;
  isse channel terminate ho sakta hai.
- YPP application ka review aam taur par **~1 mahina** lagta hai. Income tabhi shuru hogi jab application approve ho.

## Free AI kahan se aata hai

| Kaam | Service | Key chahiye? |
| --- | --- | --- |
| Script | Kilo AI Gateway, OVHcloud AI Endpoints (keyless), ya Gemini / Groq / OpenRouter (free key) | Nahi (key optional) |
| Tasveer | Pollinations image API (model: Sana) | Nahi |
| Awaaz | Microsoft Edge neural voices (`edge-tts`) | Nahi |
| Video | ffmpeg (imageio-ffmpeg ke saath aata hai) | Nahi |
| Upload + stats | YouTube Data API v3 + YouTube Analytics API | Google OAuth |

Key lagana ho to `.env.example` ko `.env` bana kar usme free key daal do
(Gemini: https://aistudio.google.com/apikey, Groq: https://console.groq.com/keys,
OpenRouter: https://openrouter.ai/keys). Isse script jaldi banti hai aur rate limit kam lagta hai.

## Speed ke baare me

- Free image API ek time par ek image deta hai, isliye har tasveer ke beech ~10–45 sec ka intezaar hota hai.
- 5 scenes wali video ko banne me aam taur par 4–7 minute lagte hain.
- Video banne ke baad panel me turant dikhti hai (quality checks ke saath). Auto Pilot on ho to quality pass hote hi upload hoti hai.
- Server band hone par local Auto Pilot ruk jata hai; `./run.sh` se dobara chalu hota hai.
  Bina server chalaye 24x7 chalane ke liye upar wala GitHub Actions tareeka use karo.

## Kaise chalayein

```bash
./run.sh
```

Phir browser me `http://localhost:3000` kholo (ya is machine ka preview link).

## Files

```
app/
  main.py       web panel + API + OAuth callback + autopilot endpoints
  ai.py         free AI script writer (providers + natural script prompt)
  media.py      free image + free voice (rate/pitch + word timings)
  video.py      ffmpeg video builder (zoom, word captions, title, thumbnail text)
  quality.py    upload se pehle 12-point quality check
  autopilot.py  background agent: stats -> top topic -> nayi video -> upload
  runner.py     headless runner (GitHub Actions / cron ke liye)
  youtube.py    Google login, channel info, upload, thumbnail, stats/analytics
  jobs.py       video banane ka pura flow
  static/       web panel (HTML/CSS/JS)
.github/workflows/autopilot.yml   GitHub ka har-ghante wala schedule
scripts/save_data.sh              data ko autopilot-data branch me save karta hai
assets/fonts/   Noto Sans + Noto Sans Devanagari
data/           settings, jobs, videos, tokens, autopilot state (gitignore me hai)
```
