/* YouTube AI Agent - frontend */
const $ = (id) => document.getElementById(id);

const state = {
  cfg: null,
  status: null,
  auto: null,
  autoDirty: false,
  jobs: [],
  current: null,
  pollTimer: null,
};

async function api(path, opts) {
  const init = opts ? { ...opts } : {};
  if (init.body && typeof init.body !== "string") {
    init.body = JSON.stringify(init.body);
    init.headers = { "Content-Type": "application/json", ...(init.headers || {}) };
  }
  const r = await fetch(path, init);
  let data = null;
  try { data = await r.json(); } catch (e) { /* ignore */ }
  if (!r.ok) {
    const msg = (data && (data.detail || data.message)) || ("Request fail: " + r.status);
    throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
  }
  return data;
}

let toastTimer = null;
function toast(msg, isErr) {
  const t = $("toast");
  t.textContent = msg;
  t.className = "toast" + (isErr ? " err" : "");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.add("hidden"), 4200);
}

const fmtNum = (n) => Number(n || 0).toLocaleString("en-IN");
function timeAgo(ts) {
  const s = Math.max(1, Math.floor(Date.now() / 1000 - ts));
  if (s < 60) return s + " sec pehle";
  if (s < 3600) return Math.floor(s / 60) + " min pehle";
  if (s < 86400) return Math.floor(s / 3600) + " ghante pehle";
  return Math.floor(s / 86400) + " din pehle";
}
function fmtWait(sec) {
  sec = Math.max(0, Math.floor(sec));
  if (sec < 60) return sec + " sec";
  if (sec < 3600) return Math.floor(sec / 60) + " min";
  return Math.floor(sec / 3600) + " ghante " + Math.floor((sec % 3600) / 60) + " min";
}
const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

/* ---------------- settings ---------------- */
function renderVoices(preferred) {
  const lang = $("set-language").value;
  const sel = $("set-voice");
  const list = state.cfg.voices.filter((v) => v.lang === lang);
  sel.innerHTML = list.map((v) => `<option value="${esc(v.id)}">${esc(v.label)}</option>`).join("");
  if (preferred && list.some((v) => v.id === preferred)) sel.value = preferred;
  else if (list.length) sel.value = list[0].id;
}

function fillSettings() {
  const s = state.cfg.settings;
  $("set-niche").value = s.niche || "";
  $("set-language").value = s.language || "hindi";
  $("set-format").value = s.format || "short";
  $("set-privacy").value = s.privacy || "public";
  $("set-scenes").value = String(s.scene_count || 5);
  $("set-category").innerHTML = state.cfg.categories
    .map((c) => `<option value="${esc(c.id)}">${esc(c.label)}</option>`).join("");
  $("set-category").value = s.category_id || "22";
  renderVoices(s.voice);
  $("yt-client-id").value = s.yt_client_id || "";
  $("yt-client-secret").value = s.yt_client_secret || "";

  const p = state.cfg.providers;
  const active = [];
  if (p.gemini) active.push("Gemini");
  if (p.groq) active.push("Groq");
  if (p.openrouter) active.push("OpenRouter");
  active.push("Kilo free gateway (bina key)", "OVHcloud free (bina key)");
  $("ai-provider-hint").textContent = "Script ke liye AI: " + active.join(" → ") +
    ". Sab free hain. Koi key lagana ho to .env file me daal do, phir script jaldi banti hai.";
}

async function saveSettings() {
  const body = {
    niche: $("set-niche").value.trim(),
    language: $("set-language").value,
    voice: $("set-voice").value,
    format: $("set-format").value,
    privacy: $("set-privacy").value,
    scene_count: Number($("set-scenes").value),
    category_id: $("set-category").value,
  };
  state.cfg = await api("/api/config", { method: "POST", body });
  toast("Settings save ho gayi.");
}

/* ---------------- auto pilot ---------------- */
function setGoal(key, value, target, hours) {
  const pct = value == null ? 0 : Math.max(0, Math.min(100, (Number(value) / target) * 100));
  $(`goal-${key}-bar`).style.width = pct.toFixed(1) + "%";
  const text = value == null ? "—" : (hours ? (Math.round(Number(value) * 10) / 10).toLocaleString("en-IN") : fmtNum(Math.round(Number(value))));
  $(`goal-${key}-text`).textContent = text + " / " + fmtNum(target);
}

function renderAutopilot() {
  const a = state.auto;
  if (!a) return;
  const s = a.settings || {};
  if (!state.autoDirty) {
    $("auto-mode").checked = !!s.auto_mode;
    $("auto-upload").checked = !!s.auto_upload;
    $("auto-posts").value = String(s.posts_per_day || 3);
    if (document.activeElement !== $("auto-queue")) $("auto-queue").value = s.topic_queue || "";
  }

  const pill = $("auto-pill");
  if (!s.auto_mode) {
    pill.textContent = "Band hai";
    pill.className = "pill";
  } else if (!a.connected) {
    pill.textContent = "YouTube ka intezaar";
    pill.className = "pill pill-amber";
  } else {
    pill.textContent = "Chalu hai";
    pill.className = "pill pill-green";
  }

  $("auto-offline").classList.toggle("hidden", !!a.connected);
  const paused = $("auto-paused");
  if (a.paused_reason && !s.auto_mode) {
    paused.textContent = "Auto mode band hua: " + a.paused_reason;
    paused.classList.remove("hidden");
  } else {
    paused.classList.add("hidden");
  }

  const g = a.goals || {};
  setGoal("subs", (g.subscribers || {}).value ?? 0, (g.subscribers || {}).target ?? 1000, false);
  setGoal("hours", (g.watch_hours || {}).value, (g.watch_hours || {}).target ?? 4000, true);
  setGoal("shorts", (g.shorts_views || {}).value ?? 0, (g.shorts_views || {}).target ?? 10000000, false);
  const note = `Aaj ${fmtNum(g.posts_today || 0)}/${fmtNum(g.posts_per_day || 3)} videos post hui. ` +
    "YouTube Partner Program: 1,000 subscribers + (4,000 watch hours ya 1 crore Shorts views 90 din me). " +
    "Shorts ke views 4,000 watch hours me nahi ginte. Watch hours sirf long videos se aate hain.";
  $("goal-note").textContent = note;

  const parts = [];
  if (a.last_plan && a.last_plan.reason) parts.push("Pichhla plan: " + a.last_plan.reason);
  if (a.next_post_at && s.auto_mode && a.connected) {
    const diff = a.next_post_at - (a.server_time || 0);
    parts.push(diff > 30 ? "Agli video tak lagbhag " + fmtWait(diff) : "Agli video abhi shuru ho sakti hai.");
  }
  if (a.last_sync) parts.push("Stats refresh: " + timeAgo(a.last_sync));
  $("auto-next").textContent = parts.join(" · ");

  const top = a.top;
  if (top && Number(top.views || 0) > 0) {
    $("auto-top").innerHTML = `<a href="${esc(top.url)}" target="_blank" rel="noopener">${esc(top.title || top.topic)}</a> — ` +
      `<b>${fmtNum(top.views)} views</b>, ${fmtNum(top.likes)} likes · Topic: ${esc(top.topic || "-")}`;
  } else if (top) {
    $("auto-top").innerHTML = `<a href="${esc(top.url)}" target="_blank" rel="noopener">${esc(top.title || top.topic)}</a> — abhi views 0 hain. Thodi der me "Stats refresh karo" dabao.`;
  } else {
    $("auto-top").textContent = "Abhi koi video upload nahi hui.";
  }

  const logs = a.log || [];
  $("auto-log").innerHTML = logs.length
    ? logs.map((l) => `<div class="log-line"><span class="muted">${timeAgo(l.ts)}</span> ${esc(l.msg)}</div>`).join("")
    : `<p class="muted">Abhi koi kaam nahi hua.</p>`;
}

async function loadAutopilot() {
  try {
    const prevPlan = state.auto && state.auto.last_plan ? state.auto.last_plan.job_id : null;
    const data = await api("/api/autopilot");
    state.auto = data;
    renderAutopilot();
    const newPlan = data.last_plan && data.last_plan.job_id;
    if (prevPlan && newPlan && newPlan !== prevPlan) {
      try {
        const job = await api("/api/jobs/" + newPlan);
        showJob(job);
        loadHistory();
      } catch (e) { /* ignore */ }
    }
  } catch (e) { /* ignore auto refresh errors */ }
}

async function saveAutopilot() {
  const body = {
    auto_mode: $("auto-mode").checked,
    auto_upload: $("auto-upload").checked,
    posts_per_day: Number($("auto-posts").value),
    topic_queue: $("auto-queue").value,
  };
  const data = await api("/api/autopilot", { method: "POST", body });
  state.autoDirty = false;
  state.auto = data;
  renderAutopilot();
  toast(body.auto_mode ? "Auto Pilot save ho gaya." : "Auto Pilot band kar diya.");
  if (body.auto_mode && !data.connected) {
    toast("Auto Pilot save hua. Ab neeche YouTube se judo, phir ye apne aap chalega.", true);
  }
}

async function autoRunNow() {
  const btn = $("btn-auto-run");
  btn.disabled = true;
  btn.textContent = "⏳ Shuru ho raha hai...";
  try {
    const res = await api("/api/autopilot/run-now", { method: "POST" });
    if (res.auto) { state.auto = res.auto; state.autoDirty = false; renderAutopilot(); }
    toast(res.message || "Ho gaya.");
    if (res.job) {
      showJob(res.job);
      loadHistory();
    }
  } catch (e) {
    toast(e.message, true);
  } finally {
    btn.disabled = false;
    btn.textContent = "Abhi ek video banao";
  }
}

async function autoSync() {
  const btn = $("btn-auto-sync");
  btn.disabled = true;
  btn.textContent = "⏳ Refresh ho raha hai...";
  try {
    const data = await api("/api/autopilot/sync", { method: "POST" });
    state.auto = data;
    renderAutopilot();
    loadHistory();
    toast("Stats refresh ho gaye.");
  } catch (e) {
    toast(e.message, true);
  } finally {
    btn.disabled = false;
    btn.textContent = "Stats refresh karo";
  }
}

/* ---------------- channel ---------------- */
function renderChannel() {
  const st = state.status;
  const badge = $("yt-badge");
  if (st.connected && st.channel) {
    badge.textContent = "● YouTube: " + st.channel.title;
    badge.className = "badge badge-on";
  } else {
    badge.textContent = st.connected ? "● YouTube juda hai" : "YouTube: juda nahi";
    badge.className = "badge " + (st.connected ? "badge-on" : "badge-off");
  }

  $("redirect-uri").textContent = st.redirect_uri;

  if (!st.connected) {
    $("not-connected").classList.remove("hidden");
    $("connected").classList.add("hidden");
    if (st.channel_error) {
      $("yt-error").textContent = st.channel_error;
      $("yt-error").classList.remove("hidden");
    } else {
      $("yt-error").classList.add("hidden");
    }
    return;
  }

  $("not-connected").classList.add("hidden");
  $("connected").classList.remove("hidden");
  const ch = st.channel;
  if (!ch) {
    $("ch-error").textContent = st.channel_error || "Channel ki jaankari nahi mili.";
    $("ch-error").classList.remove("hidden");
    return;
  }
  $("ch-error").classList.add("hidden");
  $("ch-avatar").src = ch.avatar || "";
  $("ch-title").textContent = ch.title + (ch.custom_url ? "  (" + ch.custom_url + ")" : "");
  $("ch-stats").textContent = `${fmtNum(ch.subscribers)} subscribers · ${fmtNum(ch.video_count)} videos · ${fmtNum(ch.views)} views`;

  const recent = ch.recent || [];
  $("recent-list").innerHTML = recent.length
    ? recent.map((v) => `
      <a class="recent-item" href="https://www.youtube.com/watch?v=${esc(v.id)}" target="_blank" rel="noopener">
        <img src="${esc(v.thumbnail)}" alt="" loading="lazy">
        <div>
          <div class="r-title">${esc(v.title)}</div>
          <div class="r-meta">${fmtNum(v.views)} views · ${fmtNum(v.likes)} likes · ${esc(v.privacy)} · ${esc((v.published_at || "").slice(0, 10))}</div>
        </div>
      </a>`).join("")
    : `<p class="muted">Abhi channel par koi video nahi hai.</p>`;
}

async function loadStatus() {
  try {
    state.status = await api("/api/youtube/status");
  } catch (e) {
    state.status = { connected: false, redirect_uri: location.origin + "/oauth/callback", has_client: false, channel: null };
  }
  renderChannel();
}

async function connectYouTube() {
  const cid = $("yt-client-id").value.trim();
  const secret = $("yt-client-secret").value.trim();
  if (!cid || !secret) {
    toast("Pehle Client ID aur Client Secret daalo.", true);
    return;
  }
  try {
    state.cfg = await api("/api/config", { method: "POST", body: { yt_client_id: cid, yt_client_secret: secret } });
    const res = await api("/api/youtube/auth-url");
    window.location.href = res.auth_url;
  } catch (e) {
    toast(e.message, true);
  }
}

/* ---------------- studio / jobs ---------------- */
const RUNNING = ["queued", "script", "images", "voice", "video"];

function showProgress(job) {
  $("progress-box").classList.remove("hidden");
  $("bar-fill").style.width = (job.progress || 0) + "%";
  $("job-percent").textContent = (job.progress || 0) + "%";
  $("job-step").textContent = job.step || "";
  if (job.status === "failed") {
    $("job-step").textContent = "❌ " + (job.error || job.step || "Kuch galat ho gaya");
    $("bar-fill").style.background = "#dc2626";
  } else {
    $("bar-fill").style.background = "";
  }
}

function renderQuality(job) {
  const box = $("quality-box");
  const q = job.quality;
  if (!q || !Array.isArray(q.checks) || !q.checks.length) {
    box.className = "quality-box hidden";
    box.innerHTML = "";
    return;
  }
  const bad = q.checks.filter((c) => !c.ok).length;
  box.className = "quality-box " + (q.ok ? "q-pass" : "q-fail");
  box.innerHTML = `<div class="q-head">${q.ok ? "✅ Quality check pass" : "⚠️ Quality check me dikkat (" + bad + ")"}</div>` +
    "<ul>" + q.checks.map((c) =>
      `<li class="${c.ok ? "ok" : "bad"}">${c.ok ? "✓" : "✗"} ${esc(c.name)}${c.detail ? " — " + esc(c.detail) : ""}</li>`
    ).join("") + "</ul>" +
    (q.ok ? "" : `<div class="q-note">Auto Pilot ise upload nahi karega. Aap phir bhi neeche se khud post kar sakte ho.</div>`);
  box.classList.remove("hidden");
}

function showResult(job) {
  $("result-box").classList.remove("hidden");
  const isShort = (job.format || state.cfg.settings.format || "short") !== "landscape";
  $("phone-frame").className = "phone" + (isShort ? "" : " landscape");
  const v = $("video-player");
  const src = `/api/jobs/${job.id}/video?t=${Math.round(job.created_at || 0)}`;
  if (!v.src.endsWith(src)) v.src = src;
  $("result-title").textContent = job.topic || "";

  const sc = job.script || {};
  if (document.activeElement !== $("upd-title")) $("upd-title").value = (job.upload && job.upload.title) || sc.title || "";
  if (document.activeElement !== $("upd-desc")) $("upd-desc").value = sc.description || "";
  if (!job.upload) $("upd-privacy").value = state.cfg.settings.privacy || "public";
  $("upd-tags").innerHTML = (sc.tags || []).map((t) => `<span class="tag">#${esc(t)}</span>`).join("");
  renderQuality(job);
  renderUploadState(job);
}

function renderUploadState(job) {
  const box = $("upload-msg");
  const btn = $("btn-upload");
  box.className = "upload-msg";
  if (job.upload_status === "uploading") {
    btn.disabled = true;
    btn.textContent = "⏳ Upload ho raha hai...";
    box.classList.remove("hidden");
    box.innerHTML = `<div class="progress-box" style="margin-top:0"><div class="progress-row" style="margin-top:0"><span>YouTube par upload chal raha hai. Video bada hai to 1-2 minute lag sakte hain...</span></div></div>`;
    return;
  }
  if (job.upload_status === "done" && job.upload) {
    btn.disabled = true;
    btn.textContent = "✅ Post ho gayi";
    const u = job.upload;
    const fmt = job.format || state.cfg.settings.format || "short";
    const link = (fmt === "short" && u.shorts_url) ? u.shorts_url : u.url;
    let extra = "";
    if (u.privacy === "private" && u.requested_privacy && u.requested_privacy !== "private") {
      extra = `<div class="warn-box">Video upload ho gayi, par YouTube ne ise <b>Private</b> rakha hai. Iska matlab aapka Google Cloud project abhi verify nahi hai. YouTube Studio se video ko Public karo, ya Google ke API audit form me request daalo.</div>`;
    } else if (u.privacy === "unlisted") {
      extra = `<div class="warn-box">Video <b>Unlisted</b> hai: sirf link wale dekh sakte hain.</div>`;
    }
    box.innerHTML = `<div class="ok-box">🎉 Video YouTube par post ho gayi! <a href="${esc(link)}" target="_blank" rel="noopener"><b>Video kholo</b></a>${u.thumbnail_set ? " · Thumbnail bhi lag gaya" : ""}</div>${extra}`;
    return;
  }
  if (job.upload_status === "failed") {
    btn.disabled = false;
    btn.textContent = "▶ YouTube par post karo";
    box.innerHTML = `<div class="error-box">Upload fail hua: ${esc(job.upload_error || "Anjaan error")}</div>`;
    return;
  }
  btn.disabled = false;
  btn.textContent = "▶ YouTube par post karo";
  box.classList.add("hidden");
  box.innerHTML = "";
}

function showJob(job) {
  state.current = job;
  $("result-box").classList.add("hidden");
  const running = RUNNING.includes(job.status);
  if (running) {
    showProgress(job);
    $("result-box").classList.add("hidden");
  } else if (job.status === "failed") {
    showProgress(job);
  } else if (job.status === "ready") {
    $("progress-box").classList.add("hidden");
    showResult(job);
  }
  ensurePolling();
}

async function createJob() {
  const btn = $("btn-create");
  const topic = $("topic").value.trim();
  btn.disabled = true;
  btn.textContent = "⏳ Shuru ho raha hai...";
  try {
    const job = await api("/api/jobs", { method: "POST", body: { topic } });
    $("topic").value = "";
    $("result-box").classList.add("hidden");
    showProgress(job);
    state.current = job;
    ensurePolling();
    loadHistory();
  } catch (e) {
    toast(e.message, true);
  } finally {
    btn.disabled = false;
    btn.textContent = "🎬 Video banao";
  }
}

async function uploadCurrent() {
  const job = state.current;
  if (!job) return;
  if (!state.status.connected) {
    toast("Pehle 'YouTube se judo' karo.", true);
    return;
  }
  const title = $("upd-title").value.trim();
  if (!title) { toast("Title likho.", true); return; }
  try {
    const updated = await api(`/api/jobs/${job.id}/upload`, {
      method: "POST",
      body: { title, description: $("upd-desc").value, privacy: $("upd-privacy").value },
    });
    state.current = updated;
    renderUploadState(updated);
    ensurePolling();
  } catch (e) {
    toast(e.message, true);
  }
}

function stopPolling() {
  if (state.pollTimer) { clearTimeout(state.pollTimer); state.pollTimer = null; }
}

function ensurePolling(delay) {
  if (state.pollTimer) return;
  const tick = async () => {
    state.pollTimer = null;
    const job = state.current;
    if (!job) return;
    try {
      const fresh = await api(`/api/jobs/${job.id}`);
      const prevStatus = job.status;
      const prevUp = job.upload_status;
      state.current = fresh;

      if (RUNNING.includes(fresh.status)) {
        showProgress(fresh);
      } else {
        if (prevStatus !== fresh.status) {
          if (fresh.status === "ready") {
            $("progress-box").classList.add("hidden");
            showResult(fresh);
            toast("Video taiyar hai! 🎉");
            loadHistory();
            loadAutopilot();
          } else if (fresh.status === "failed") {
            showProgress(fresh);
            loadHistory();
            loadAutopilot();
          }
        }
        if (fresh.status === "ready" && prevUp !== fresh.upload_status) {
          renderUploadState(fresh);
          if (fresh.upload_status === "done") {
            toast("Video YouTube par post ho gayi! 🎉");
            loadStatus();
            loadHistory();
            loadAutopilot();
          } else if (fresh.upload_status === "failed") {
            toast("Upload fail hua: " + (fresh.upload_error || ""), true);
            loadAutopilot();
          }
        }
      }

      const autoOn = !!(state.auto && state.auto.settings && state.auto.settings.auto_mode &&
        state.auto.settings.auto_upload && state.status && state.status.connected);
      const keep = RUNNING.includes(fresh.status) || fresh.upload_status === "uploading" ||
        (fresh.status === "ready" && fresh.upload_status == null && fresh.auto && autoOn);
      if (keep) state.pollTimer = setTimeout(tick, RUNNING.includes(fresh.status) ? 2000 : 5000);
    } catch (e) {
      state.pollTimer = setTimeout(tick, 4000);
    }
  };
  state.pollTimer = setTimeout(tick, delay || 1000);
}

/* ---------------- history ---------------- */
function statusPill(job) {
  if (job.upload_status === "done") return `<span class="pill pill-green">YouTube par posted</span>`;
  if (job.upload_status === "uploading") return `<span class="pill pill-amber">Upload ho rahi hai</span>`;
  if (RUNNING.includes(job.status)) return `<span class="pill pill-amber">Ban rahi hai</span>`;
  if (job.status === "failed") return `<span class="pill pill-red">Fail</span>`;
  if (job.status === "ready") {
    if (job.quality && !job.quality.ok) return `<span class="pill pill-red">Quality fail</span>`;
    return `<span class="pill pill-blue">Taiyar</span>`;
  }
  return `<span class="pill">${esc(job.status)}</span>`;
}

async function loadHistory() {
  try {
    const res = await api("/api/jobs");
    state.jobs = res.jobs || [];
  } catch (e) { state.jobs = []; }
  const list = $("history-list");
  if (!state.jobs.length) {
    list.innerHTML = `<p class="muted">Abhi koi video nahi bani.</p>`;
    return;
  }
  list.innerHTML = state.jobs.map((j) => {
    const title = (j.script && j.script.title) || j.topic || "Topic AI ne chuna";
    const thumb = j.has_thumbnail
      ? `<img src="/api/jobs/${esc(j.id)}/thumbnail?t=${Math.floor(j.created_at)}" alt="">`
      : `<div class="thumb-ph">▶</div>`;
    const link = j.upload_status === "done" && j.upload ? `<a href="${esc(j.upload.url)}" target="_blank" rel="noopener">YouTube par dekho</a>` : "";
    return `<div class="history-item">
      ${thumb}
      <div class="history-main">
        <div class="history-title">${esc(title)}</div>
        <div class="history-meta">${statusPill(j)} ${j.auto ? '<span class="pill">Auto</span>' : ""} <span class="muted">${timeAgo(j.created_at)}</span> ${link}</div>
      </div>
      <button class="btn btn-small" data-open="${esc(j.id)}" type="button">Kholo</button>
    </div>`;
  }).join("");
  list.querySelectorAll("[data-open]").forEach((b) => {
    b.addEventListener("click", async () => {
      try {
        const job = await api("/api/jobs/" + b.dataset.open);
        showJob(job);
        window.scrollTo({ top: 0, behavior: "smooth" });
      } catch (e) { toast(e.message, true); }
    });
  });
}

/* ---------------- init ---------------- */
async function init() {
  const params = new URLSearchParams(location.search);
  if (params.get("connected")) {
    toast("YouTube jud gaya! 🎉");
    history.replaceState(null, "", "/");
  } else if (params.get("connect_error")) {
    toast("YouTube login fail hua. Phir se try karo.", true);
    history.replaceState(null, "", "/");
  }

  try {
    state.cfg = await api("/api/config");
  } catch (e) {
    toast("Config load nahi hua: " + e.message, true);
    return;
  }
  fillSettings();
  await loadStatus();
  await loadHistory();
  await loadAutopilot();

  // Agar YouTube jud chuka hai aur auto mode on hai to agent ko turant jagao.
  if (state.status.connected && state.auto && state.auto.settings && state.auto.settings.auto_mode) {
    api("/api/autopilot", { method: "POST", body: { auto_mode: true } }).catch(() => {});
  }

  // open newest running/ready job if any
  const newest = state.jobs.find((j) => RUNNING.includes(j.status) || j.status === "ready" || j.upload_status === "uploading");
  if (newest) {
    try { showJob(await api("/api/jobs/" + newest.id)); } catch (e) { /* ignore */ }
  }

  $("set-language").addEventListener("change", () => renderVoices(null));
  $("btn-save-settings").addEventListener("click", () => saveSettings().catch((e) => toast(e.message, true)));
  $("btn-create").addEventListener("click", createJob);
  $("topic").addEventListener("keydown", (e) => { if (e.key === "Enter") createJob(); });
  $("btn-upload").addEventListener("click", uploadCurrent);

  ["auto-mode", "auto-upload", "auto-posts", "auto-queue"].forEach((id) => {
    $(id).addEventListener("input", () => { state.autoDirty = true; });
    $(id).addEventListener("change", () => { state.autoDirty = true; });
  });
  $("btn-auto-save").addEventListener("click", () => saveAutopilot().catch((e) => toast(e.message, true)));
  $("btn-auto-run").addEventListener("click", autoRunNow);
  $("btn-auto-sync").addEventListener("click", autoSync);
  setInterval(() => { if (!document.hidden) loadAutopilot(); }, 15000);
  setInterval(() => { if (!document.hidden) loadStatus(); }, 60000);

  $("btn-save-yt").addEventListener("click", async () => {
    try {
      state.cfg = await api("/api/config", {
        method: "POST",
        body: { yt_client_id: $("yt-client-id").value.trim(), yt_client_secret: $("yt-client-secret").value.trim() },
      });
      toast("Client ID / Secret save ho gaya.");
      loadStatus();
    } catch (e) { toast(e.message, true); }
  });
  $("btn-connect").addEventListener("click", connectYouTube);
  $("btn-copy-uri").addEventListener("click", async () => {
    const txt = $("redirect-uri").textContent;
    try {
      await navigator.clipboard.writeText(txt);
      toast("Redirect URI copy ho gaya.");
    } catch (e) {
      const r = document.createRange();
      r.selectNodeContents($("redirect-uri"));
      const sel = window.getSelection();
      sel.removeAllRanges();
      sel.addRange(r);
      toast("URI select ho gaya. Ctrl+C dabao.");
    }
  });
  $("btn-export").addEventListener("click", async () => {
    try {
      const res = await api("/api/youtube/export");
      const txt = res.setup || "";
      try {
        await navigator.clipboard.writeText(txt);
        toast("Setup copy ho gaya. GitHub repo ke YOUTUBE_AUTH secret me paste karo.");
      } catch (e) {
        const box = $("export-box");
        const ta = $("export-text");
        ta.value = txt;
        box.classList.remove("hidden");
        ta.focus();
        ta.select();
        toast("Setup select ho gaya. Ctrl+C dabao.");
      }
    } catch (e) { toast(e.message, true); }
  });
  $("btn-disconnect").addEventListener("click", async () => {
    try {
      await api("/api/youtube/disconnect", { method: "POST" });
      toast("YouTube disconnect ho gaya.");
      loadStatus();
      loadAutopilot();
    } catch (e) { toast(e.message, true); }
  });
  $("btn-refresh-ch").addEventListener("click", async () => { await loadStatus(); await loadAutopilot(); toast("Channel refresh ho gaya."); });
}

init();
