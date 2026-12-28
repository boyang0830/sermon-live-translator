import { Pcm24kPlayer } from "/static/audio-player.js?v=9";
import { QwenWebRtcClient } from "/static/qwen-webrtc.js?v=7";

const PREFS_KEY = "sermon_mobile_host_prefs_v4";
const PREV_PREFS_KEY = "sermon_mobile_host_prefs_v3";
const MEETING_STORAGE_KEY = "sermon_mobile_host_meeting_v1";
const FALLBACK_BIBLE_VERSIONS = [
  { id: "NIV", label: "NIV · New International Version" },
  { id: "ESV", label: "ESV · English Standard Version" },
  { id: "KJV", label: "KJV · King James Version（古典公版 / 免 Key 直拉）" },
  { id: "WEB", label: "WEB · World English Bible（现代公版 / 免 Key 直拉）" },
];

const el = {
  statusDot: document.getElementById("statusDot"),
  statusSubtitle: document.getElementById("statusSubtitle"),
  headerQrBtn: document.getElementById("headerQrBtn"),
  listenerCount: document.getElementById("listenerCount"),
  logoutBtn: document.getElementById("logoutBtn"),

  authGate: document.getElementById("authGate"),
  authDesc: document.getElementById("authDesc"),
  authForm: document.getElementById("authForm"),
  hostPinInput: document.getElementById("hostPinInput"),
  authError: document.getElementById("authError"),

  alertBanner: document.getElementById("alertBanner"),
  dirZhEnBtn: document.getElementById("dirZhEnBtn"),
  dirEnZhBtn: document.getElementById("dirEnZhBtn"),
  sceneSermonBtn: document.getElementById("sceneSermonBtn"),
  sceneMeetingBtn: document.getElementById("sceneMeetingBtn"),
  sceneHint: document.getElementById("sceneHint"),
  modelSelect: document.getElementById("modelSelect"),

  statusText: document.getElementById("statusText"),
  timerText: document.getElementById("timerText"),
  costText: document.getElementById("costText"),
  startBtn: document.getElementById("startBtn"),
  liveActions: document.getElementById("liveActions"),
  pauseBtn: document.getElementById("pauseBtn"),
  stopBtn: document.getElementById("stopBtn"),
  vuFill: document.getElementById("vuFill"),
  vuPct: document.getElementById("vuPct"),
  monitorAudioToggle: document.getElementById("monitorAudioToggle"),

  miniQrImg: document.getElementById("miniQrImg"),
  qrListenerBadge: document.getElementById("qrListenerBadge"),
  listenUrlText: document.getElementById("listenUrlText"),
  expandQrBtn: document.getElementById("expandQrBtn"),
  shareLinkBtn: document.getElementById("shareLinkBtn"),

  captionFeed: document.getElementById("captionFeed"),
  captionEmpty: document.getElementById("captionEmpty"),
  clearCaptionsBtn: document.getElementById("clearCaptionsBtn"),

  hostScriptureCard: document.getElementById("hostScriptureCard"),
  hostScriptureRef: document.getElementById("hostScriptureRef"),
  hostScriptureVer: document.getElementById("hostScriptureVer"),
  hostScriptureText: document.getElementById("hostScriptureText"),
  dismissHostScriptureBtn: document.getElementById("dismissHostScriptureBtn"),

  minutesCard: document.getElementById("minutesCard"),
  transcriptCountBadge: document.getElementById("transcriptCountBadge"),
  resetMeetingLogBtn: document.getElementById("resetMeetingLogBtn"),
  meetingTitleInput: document.getElementById("meetingTitleInput"),
  minutesLangSelect: document.getElementById("minutesLangSelect"),
  generateMinutesBtn: document.getElementById("generateMinutesBtn"),
  generateProgressWrap: document.getElementById("generateProgressWrap"),
  generateProgressLabel: document.getElementById("generateProgressLabel"),
  generateProgressPct: document.getElementById("generateProgressPct"),
  generateProgressFill: document.getElementById("generateProgressFill"),
  minutesStatusHint: document.getElementById("minutesStatusHint"),
  minutesEditor: document.getElementById("minutesEditor"),
  translateMinutesBtn: document.getElementById("translateMinutesBtn"),
  translateProgressWrap: document.getElementById("translateProgressWrap"),
  translateProgressLabel: document.getElementById("translateProgressLabel"),
  translateProgressPct: document.getElementById("translateProgressPct"),
  translateProgressFill: document.getElementById("translateProgressFill"),
  minutesEnSection: document.getElementById("minutesEnSection"),
  minutesEnEditor: document.getElementById("minutesEnEditor"),
  hideMinutesEnBtn: document.getElementById("hideMinutesEnBtn"),
  copyEnMinutesBtn: document.getElementById("copyEnMinutesBtn"),
  copyBilingualMinutesBtn: document.getElementById("copyBilingualMinutesBtn"),
  shareMinutesBtn: document.getElementById("shareMinutesBtn"),
  copyMinutesBtn: document.getElementById("copyMinutesBtn"),
  rawTranscriptDetails: document.getElementById("rawTranscriptDetails"),
  rawTranscriptSummary: document.getElementById("rawTranscriptSummary"),
  rawTranscriptEditor: document.getElementById("rawTranscriptEditor"),
  syncRawTranscriptBtn: document.getElementById("syncRawTranscriptBtn"),
  hostToast: document.getElementById("hostToast"),

  moreSettingsSummary: document.getElementById("moreSettingsSummary"),
  bibleVersionField: document.getElementById("bibleVersionField"),
  scripturePassageField: document.getElementById("scripturePassageField"),
  contextLabel: document.getElementById("contextLabel"),
  bibleVersionSelect: document.getElementById("bibleVersionSelect"),
  scripturePassageInput: document.getElementById("scripturePassageInput"),
  contextInput: document.getElementById("contextInput"),
  roomPinInput: document.getElementById("roomPinInput"),
  savePinBtn: document.getElementById("savePinBtn"),
  roomPinHint: document.getElementById("roomPinHint"),

  qrModal: document.getElementById("qrModal"),
  bigQrImg: document.getElementById("bigQrImg"),
  bigQrUrl: document.getElementById("bigQrUrl"),
  bigQrPin: document.getElementById("bigQrPin"),
  bigQrPinVal: document.getElementById("bigQrPinVal"),
  modalShareBtn: document.getElementById("modalShareBtn"),
  closeQrModalBtn: document.getElementById("closeQrModalBtn"),
};

const state = {
  isLocal: false,
  config: null,
  direction: "zh-en",
  sceneMode: "meeting",
  running: false,
  paused: false,
  ws: null,
  broadcastWs: null,
  webrtcClient: null,
  activeTransport: "websocket", // "webrtc" | "websocket"
  captureCtx: null,
  mediaStream: null,
  workletNode: null,
  wakeLock: null,
  timerHandle: null,
  startedAtMs: null,
  pollHandle: null,
  toastTimer: null,
  scriptureAutoClearTimer: null,

  listenUrl: `${window.location.origin}/listen`,
  roomPin: "",
  sessionGen: 0,
  activeAudioTurnId: null,
  entriesByTurn: new Map(),
  turnOrder: [],

  // Full chronological meeting record for Deacon Board summary & action items (never truncated at 40)
  meetingTurns: new Map(),
  meetingTurnOrder: [],
  rawTranscriptEdited: false,
  meetingSaveTimer: null,
  rawEditorSyncTimer: null,
  storageQuotaWarned: false,
};

const player = new Pcm24kPlayer({
  lookaheadSeconds: 0.35,
  maxBufferSeconds: 12.0,
  enableKeepAlive: true,
  audioSessionType: "play-and-record",
});

function ensureCaptureAudioSession() {
  // iOS Safari 17+ / iOS Chrome (WKWebView) rejects getUserMedia when navigator.audioSession.type
  // is "playback" (e.g., after visiting /listen or using audio playback). Switch to "play-and-record"
  // (falling back to "auto") before opening the microphone.
  if (typeof navigator === "undefined" || !navigator.audioSession) return;
  try {
    navigator.audioSession.type = "play-and-record";
  } catch {
    try {
      navigator.audioSession.type = "auto";
    } catch {
      // Ignore on browsers where audioSession is read-only
    }
  }
}

function loadPrefs() {
  try {
    const raw = localStorage.getItem(PREFS_KEY);
    if (raw) return JSON.parse(raw);
    const prevRaw =
      localStorage.getItem(PREV_PREFS_KEY) ||
      localStorage.getItem("sermon_mobile_host_prefs_v2") ||
      localStorage.getItem("sermon_mobile_host_prefs_v1");
    if (prevRaw) {
      const prev = JSON.parse(prevRaw);
      // Migrate preferences while applying new default model: Gemini 3.5 Live Translate
      delete prev.model;
      return prev;
    }
    return {};
  } catch {
    return {};
  }
}

function savePrefs() {
  try {
    localStorage.setItem(
      PREFS_KEY,
      JSON.stringify({
        direction: state.direction,
        sceneMode: state.sceneMode,
        model: el.modelSelect.value,
        bibleVersion: el.bibleVersionSelect?.value || "ESV",
        scripturePassage: el.scripturePassageInput?.value || "",
        context: el.contextInput.value,
      })
    );
  } catch {
    // Ignore
  }
}

const SCRIPTURE_AUTO_CLEAR_MS = 60_000;

function renderHostScriptureCard(card) {
  clearTimeout(state.scriptureAutoClearTimer);
  state.scriptureAutoClearTimer = null;
  if (!el.hostScriptureCard) return;
  if (!card || !card.text) {
    el.hostScriptureCard.classList.add("hidden");
    return;
  }
  el.hostScriptureRef.textContent = card.reference || "";
  el.hostScriptureVer.textContent = card.version || "ESV";
  el.hostScriptureText.textContent = card.text || "";
  el.hostScriptureCard.classList.remove("hidden");

  const rawMs = Number(card.auto_clear_ms);
  const autoClearMs = Number.isFinite(rawMs) && rawMs > 0 ? rawMs : SCRIPTURE_AUTO_CLEAR_MS;
  state.scriptureAutoClearTimer = setTimeout(() => {
    renderHostScriptureCard(null);
  }, autoClearMs);
}

function showAlert(msg, kind = "error") {
  if (!msg) {
    el.alertBanner.classList.add("hidden");
    return;
  }
  el.alertBanner.textContent = msg;
  el.alertBanner.className = `alert-banner${kind === "info" ? " info" : ""}`;
}

function formatClock(ms) {
  const totalSec = Math.max(0, Math.floor(ms / 1000));
  const m = String(Math.floor(totalSec / 60)).padStart(2, "0");
  const s = String(totalSec % 60).padStart(2, "0");
  return `${m}:${s}`;
}

function setDirection(dir) {
  if (state.running) return;
  state.direction = dir === "en-zh" ? "en-zh" : "zh-en";
  el.dirZhEnBtn.classList.toggle("active", state.direction === "zh-en");
  el.dirEnZhBtn.classList.toggle("active", state.direction === "en-zh");
  savePrefs();
}

function updateSceneHint() {
  const isMeeting = state.sceneMode === "meeting";
  const isQwen = String(el.modelSelect?.value || "").startsWith("qwen");
  if (el.sceneHint) {
    if (isMeeting) {
      el.sceneHint.textContent = isQwen
        ? "执事会/会议（Qwen3.8 服务端直推）：本机静音收音、听众端清晰播报，已关闭圣经弹窗，会后可一键生成中文总结与英文版。"
        : "执事会/会议（Gemini 3.5）：口语会议模式，美方偶尔说英文时自动静音不复述，会后可一键生成中文总结与英文版。";
    } else {
      el.sceneHint.textContent =
        "单人讲道：锁定主讲员音色，开启自动圣经经文卡片与基督教神学术语词典。";
    }
  }
  if (el.startBtn && !state.running) {
    el.startBtn.textContent = isMeeting ? "🎙 开始多人会议同传" : "🎙 开始小组同声传译";
  }
  if (el.bibleVersionField) el.bibleVersionField.classList.toggle("hidden", isMeeting);
  if (el.scripturePassageField) el.scripturePassageField.classList.toggle("hidden", isMeeting);
  if (el.moreSettingsSummary) {
    el.moreSettingsSummary.textContent = isMeeting
      ? "会议背景术语 & 听众口令（可选）"
      : "圣经译本、经文预载 & 听众口令（可选）";
  }
  if (el.contextLabel) {
    el.contextLabel.textContent = isMeeting
      ? "本次会议主题、人名与专有术语（开播前填写生效）"
      : "本次聚会经文、主题与术语（开播前填写生效）";
  }
  if (el.contextInput) {
    el.contextInput.placeholder = isMeeting
      ? "例：产品季度复盘；项目名=Alpha；人名与简称（每行可写 原词=英文）"
      : "例：罗马书 8 章；称义=justification；圣灵=the Holy Spirit";
  }
}

function setSceneMode(mode, persist = true) {
  if (state.running) return;
  state.sceneMode = mode === "meeting" ? "meeting" : "sermon";
  el.sceneSermonBtn?.classList.toggle("active", state.sceneMode === "sermon");
  el.sceneMeetingBtn?.classList.toggle("active", state.sceneMode === "meeting");
  if (state.sceneMode === "meeting") {
    renderHostScriptureCard(null);
  }
  updateSceneHint();
  if (persist) {
    savePrefs();
  }
}

function updateListenerCount(count) {
  const n = Math.max(0, Number(count) || 0);
  el.listenerCount.textContent = String(n);
  el.qrListenerBadge.textContent = `🎧 ${n} 人在线`;
}

function updateQrDisplay(url, roomPin) {
  state.listenUrl = url || `${window.location.origin}/listen`;
  state.roomPin = roomPin || "";
  const qrSrc = `/api/qrcode?url=${encodeURIComponent(state.listenUrl)}`;

  el.listenUrlText.textContent = state.listenUrl;
  el.miniQrImg.src = qrSrc;
  el.bigQrImg.src = qrSrc;
  el.bigQrUrl.textContent = state.listenUrl;

  if (state.roomPin) {
    el.bigQrPinVal.textContent = state.roomPin;
    el.bigQrPin.classList.remove("hidden");
    el.roomPinHint.textContent = `已开启听众口令：${state.roomPin}（清空后点保存可恢复免密）。`;
  } else {
    el.bigQrPin.classList.add("hidden");
    el.roomPinHint.textContent = "当前免密扫码直进。";
  }

  if (document.activeElement !== el.roomPinInput) {
    el.roomPinInput.value = state.roomPin;
  }
}

async function refreshBroadcastStatus() {
  try {
    const res = await fetch("/api/broadcast/status");
    if (!res.ok) return;
    const data = await res.json();
    updateListenerCount(data.listener_count);
    if (data.effective_listen_url) {
      updateQrDisplay(data.effective_listen_url, data.room_pin || "");
    }
  } catch {
    // Ignore transient poll errors
  }
}

function setUiState(mode, subtitle) {
  el.statusDot.className = "status-dot";
  if (mode === "live") {
    el.statusDot.classList.add("live");
    el.statusText.textContent = "广播中";
    el.startBtn.classList.add("hidden");
    el.liveActions.classList.remove("hidden");
    el.pauseBtn.textContent = "暂停（唱诗/祷告）";
    el.modelSelect.disabled = true;
  } else if (mode === "connecting") {
    el.statusDot.classList.add("connecting");
    el.statusText.textContent = "连接中";
    el.startBtn.classList.add("hidden");
    el.liveActions.classList.remove("hidden");
    el.modelSelect.disabled = true;
  } else if (mode === "paused") {
    el.statusDot.classList.add("paused");
    el.statusText.textContent = "已暂停";
    el.pauseBtn.textContent = "恢复翻译";
  } else {
    el.statusText.textContent = "待机";
    el.startBtn.classList.remove("hidden");
    el.liveActions.classList.add("hidden");
    el.modelSelect.disabled = false;
  }
  const locked = mode === "live" || mode === "connecting" || mode === "paused";
  el.dirZhEnBtn.disabled = locked;
  el.dirEnZhBtn.disabled = locked;
  if (el.sceneSermonBtn) el.sceneSermonBtn.disabled = locked;
  if (el.sceneMeetingBtn) el.sceneMeetingBtn.disabled = locked;
  if (subtitle) {
    el.statusSubtitle.textContent = subtitle;
  }
}

async function requestWakeLock() {
  if (!("wakeLock" in navigator) || state.wakeLock) return;
  try {
    state.wakeLock = await navigator.wakeLock.request("screen");
    state.wakeLock.addEventListener("release", () => {
      state.wakeLock = null;
    });
  } catch {
    // Optional
  }
}

function releaseWakeLock() {
  if (state.wakeLock) {
    state.wakeLock.release().catch(() => {});
    state.wakeLock = null;
  }
}

function renderCaptionLine(turnId, confirmed, stash = "", append = false) {
  const key = `${state.sessionGen}:${Number(turnId)}`;
  el.captionEmpty.classList.add("hidden");
  let entry = state.entriesByTurn.get(key);
  if (!entry) {
    const node = document.createElement("div");
    node.className = "cap-line";
    const cSpan = document.createElement("span");
    const sSpan = document.createElement("span");
    sSpan.className = "cap-stash";
    node.appendChild(cSpan);
    node.appendChild(sSpan);
    el.captionFeed.appendChild(node);
    entry = { node, cSpan, sSpan, text: "", stash: "" };
    state.entriesByTurn.set(key, entry);
    state.turnOrder.push(key);
    while (state.turnOrder.length > 40) {
      const oldest = state.turnOrder.shift();
      const old = state.entriesByTurn.get(oldest);
      if (old) {
        old.node.remove();
        state.entriesByTurn.delete(oldest);
      }
    }
    for (const [id, item] of state.entriesByTurn.entries()) {
      item.node.classList.toggle("latest", id === key);
    }
  }
  if (append) {
    entry.text += confirmed || "";
    entry.stash = "";
  } else {
    entry.text = confirmed || "";
    entry.stash = stash || "";
  }
  entry.cSpan.textContent = entry.text;
  entry.sSpan.textContent = entry.stash;
  el.captionFeed.scrollTop = el.captionFeed.scrollHeight;
}

function clearCaptions() {
  state.entriesByTurn.clear();
  state.turnOrder = [];
  el.captionFeed.innerHTML = "";
  el.captionFeed.appendChild(el.captionEmpty);
  el.captionEmpty.classList.remove("hidden");
}

function todayIsoDate() {
  const d = new Date();
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

function nowHmTime() {
  const d = new Date();
  const pad = (n) => String(n).padStart(2, "0");
  return `${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function defaultMeetingTitle() {
  return `${todayIsoDate()} 教会执事会会议纪要`;
}

function showToast(message, isError = false, durationMs = 2000) {
  if (!el.hostToast || !message) return;
  clearTimeout(state.toastTimer);
  el.hostToast.classList.remove("visible");
  el.hostToast.textContent = message;
  el.hostToast.classList.toggle("error", Boolean(isError));
  // Double-frame reset guarantees CSS @keyframes toastPopIn replays visibly on EVERY click (1st, 2nd, 3rd...)
  requestAnimationFrame(() => {
    void el.hostToast?.offsetWidth;
    el.hostToast?.classList.add("visible");
    clearTimeout(state.toastTimer);
    state.toastTimer = setTimeout(() => {
      el.hostToast?.classList.remove("visible");
    }, durationMs);
  });
}

function flashButtonDone(btn, doneLabel, durationMs = 1600, restoreLabel = null) {
  if (!btn) return;
  if (restoreLabel) {
    btn.dataset.origLabel = restoreLabel;
  } else if (!btn.dataset.origLabel) {
    btn.dataset.origLabel = btn.textContent.trim();
  }
  clearTimeout(btn._flashTimer);
  btn.classList.remove("btn-done");
  void btn.offsetWidth;
  btn.textContent = doneLabel;
  btn.classList.add("btn-done");
  btn._flashTimer = setTimeout(() => {
    btn.textContent = btn.dataset.origLabel || btn.textContent;
    btn.classList.remove("btn-done");
  }, durationMs);
}

function scheduleRawEditorSync() {
  if (!el.rawTranscriptEditor || state.rawTranscriptEdited || !el.rawTranscriptDetails?.open) {
    return;
  }
  if (state.rawEditorSyncTimer) return;
  state.rawEditorSyncTimer = setTimeout(() => {
    state.rawEditorSyncTimer = null;
    if (el.rawTranscriptEditor && !state.rawTranscriptEdited && el.rawTranscriptDetails?.open) {
      el.rawTranscriptEditor.value = buildFormattedRawTranscript();
    }
  }, 500);
}

function updateTranscriptBadge() {
  const n = state.meetingTurnOrder.length;
  const editTag = state.rawTranscriptEdited ? "（已手动修改）" : "";
  if (el.transcriptCountBadge) {
    el.transcriptCountBadge.textContent = `已记 ${n} 句 · 查看/修改 ▾`;
  }
  if (el.rawTranscriptSummary) {
    el.rawTranscriptSummary.textContent = `✏️ 查看 / 修改会议原记录（${n} 句${editTag} · 可先改字再让 AI 总结）`;
  }
  scheduleRawEditorSync();
}

function getActiveRawTranscript() {
  if (state.rawTranscriptEdited) {
    const editorVal = (el.rawTranscriptEditor?.value || "").trim();
    if (editorVal) return editorVal;
  }
  const built = buildFormattedRawTranscript();
  if (built) return built;
  return (el.rawTranscriptEditor?.value || "").trim();
}

function scheduleSaveMeetingDraft() {
  if (state.meetingSaveTimer) return;
  state.meetingSaveTimer = setTimeout(() => {
    state.meetingSaveTimer = null;
    saveMeetingDraftNow();
  }, 800);
}

function saveMeetingDraftNow() {
  try {
    const turns = state.meetingTurnOrder.map((k) => ({
      key: k,
      ...state.meetingTurns.get(k),
    }));
    localStorage.setItem(
      MEETING_STORAGE_KEY,
      JSON.stringify({
        date: todayIsoDate(),
        sessionGen: state.sessionGen,
        title: el.meetingTitleInput?.value || "",
        language: el.minutesLangSelect?.value || "zh",
        minutes: el.minutesEditor?.value || "",
        minutesEn: el.minutesEnEditor?.value || "",
        rawTranscriptEdited: state.rawTranscriptEdited,
        editedRawTranscript: state.rawTranscriptEdited ? el.rawTranscriptEditor?.value || "" : "",
        turns,
      })
    );
    state.storageQuotaWarned = false;
  } catch {
    if (!state.storageQuotaWarned) {
      state.storageQuotaWarned = true;
      showToast("本机浏览器缓存已满，当前记录仍保存在内存中，请勿刷新页面并及时生成总结", true, 4500);
    }
  }
}

function loadMeetingDraft() {
  try {
    const raw = localStorage.getItem(MEETING_STORAGE_KEY);
    if (!raw) {
      if (el.meetingTitleInput && !el.meetingTitleInput.value) {
        el.meetingTitleInput.value = defaultMeetingTitle();
      }
      updateTranscriptBadge();
      return;
    }
    const saved = JSON.parse(raw);
    if (el.meetingTitleInput) {
      el.meetingTitleInput.value = saved.title || defaultMeetingTitle();
    }
    if (el.minutesLangSelect) {
      el.minutesLangSelect.value = saved.minutes && saved.language ? saved.language : "zh";
    }
    if (el.minutesEditor && saved.minutes) {
      el.minutesEditor.value = saved.minutes;
    }
    if (el.minutesEnEditor && saved.minutesEn) {
      el.minutesEnEditor.value = saved.minutesEn;
      el.minutesEnSection?.classList.remove("hidden");
    }
    let maxGen = Number(saved.sessionGen) || 0;
    if (Array.isArray(saved.turns)) {
      state.meetingTurns.clear();
      state.meetingTurnOrder = [];
      for (const item of saved.turns) {
        if (!item || !item.key) continue;
        const parsedGen = Number(String(item.key).split(":")[0]);
        if (Number.isFinite(parsedGen) && parsedGen > maxGen) {
          maxGen = parsedGen;
        }
        state.meetingTurns.set(item.key, {
          time: item.time || "",
          source: item.source || "",
          target: item.target || "",
        });
        state.meetingTurnOrder.push(item.key);
      }
    }
    // Preserve highest sessionGen so page reloads/reconnects NEVER overwrite earlier meeting turns
    state.sessionGen = Math.max(state.sessionGen, maxGen);
    state.rawTranscriptEdited = Boolean(saved.rawTranscriptEdited && saved.editedRawTranscript);
    if (el.rawTranscriptEditor && state.rawTranscriptEdited) {
      el.rawTranscriptEditor.value = saved.editedRawTranscript;
    }
    updateTranscriptBadge();
  } catch {
    if (el.meetingTitleInput && !el.meetingTitleInput.value) {
      el.meetingTitleInput.value = defaultMeetingTitle();
    }
  }
}

function recordMeetingTurn(turnId, field, text, append = false) {
  const clean = String(text || "");
  if (!clean.trim()) return;
  const key = `${state.sessionGen}:${Number(turnId)}`;
  let rec = state.meetingTurns.get(key);
  if (!rec) {
    rec = { time: nowHmTime(), source: "", target: "" };
    state.meetingTurns.set(key, rec);
    state.meetingTurnOrder.push(key);
    updateTranscriptBadge();
  }
  if (append) {
    rec[field] = (rec[field] || "") + clean;
  } else {
    rec[field] = clean;
  }
  scheduleRawEditorSync();
  scheduleSaveMeetingDraft();
}

function buildFormattedRawTranscript() {
  const lines = [];
  for (const key of state.meetingTurnOrder) {
    const rec = state.meetingTurns.get(key);
    if (!rec) continue;
    const src = (rec.source || "").trim();
    const tgt = (rec.target || "").trim();
    if (!src && !tgt) continue;
    const prefix = rec.time ? `[${rec.time}] ` : "";
    if (src && tgt) {
      lines.push(`${prefix}${src}  ||  ${tgt}`);
    } else {
      lines.push(`${prefix}${src || tgt}`);
    }
  }
  return lines.join("\n");
}

function startTaskProgress(wrap, fill, pctEl, labelEl, activeLabel) {
  let pct = 10;
  let stopped = false;
  if (wrap) {
    wrap.classList.remove("hidden", "done");
  }
  if (labelEl) labelEl.textContent = activeLabel;
  if (fill) fill.style.width = `${pct}%`;
  if (pctEl) pctEl.textContent = `${pct}%`;

  const timer = setInterval(() => {
    if (stopped) return;
    // Ease asymptotically toward 92% so user always sees smooth forward motion
    const remaining = 92 - pct;
    pct = Math.min(92, pct + Math.max(1.2, remaining * 0.16));
    const rounded = Math.round(pct);
    if (fill) fill.style.width = `${rounded}%`;
    if (pctEl) pctEl.textContent = `${rounded}%`;
  }, 260);

  return {
    succeed(doneLabel) {
      stopped = true;
      clearInterval(timer);
      if (wrap) wrap.classList.add("done");
      if (labelEl) labelEl.textContent = doneLabel;
      if (fill) fill.style.width = "100%";
      if (pctEl) pctEl.textContent = "100%";
      setTimeout(() => {
        if (wrap) {
          wrap.classList.add("hidden");
          wrap.classList.remove("done");
        }
      }, 1500);
    },
    fail() {
      stopped = true;
      clearInterval(timer);
      if (wrap) {
        wrap.classList.add("hidden");
        wrap.classList.remove("done");
      }
    },
  };
}

async function handleGenerateMinutes() {
  const rawTranscript = getActiveRawTranscript();
  if (rawTranscript.length < 10) {
    showToast("记录内容还太少，请先开会发言或展开原记录框输入内容后再生成", true, 2600);
    return;
  }

  const btn = el.generateMinutesBtn;
  const origGenLabel = "✨ 生成中文总结";
  if (btn) {
    btn.dataset.origLabel = origGenLabel;
    btn.disabled = true;
    btn.textContent = "⏳ 整理纪要中...";
  }
  const isLongMeeting = rawTranscript.length > 28000;
  if (el.minutesStatusHint) {
    el.minutesStatusHint.textContent = isLongMeeting
      ? `会议记录较长（约 ${Math.round(rawTranscript.length / 1000)}k 字），正在自动分段完整提炼全部议题与待办，请稍候...`
      : state.rawTranscriptEdited
        ? "正在根据你修改后的会议记录提炼总结与待办事项..."
        : `正在根据已记录的 ${state.meetingTurnOrder.length} 句发言提炼会议总结与待办事项...`;
  }
  showAlert("");
  const prog = startTaskProgress(
    el.generateProgressWrap,
    el.generateProgressFill,
    el.generateProgressPct,
    el.generateProgressLabel,
    isLongMeeting ? "长会议分段完整汇总中..." : "正在整理会议总结与待办..."
  );

  let succeeded = false;
  try {
    const res = await fetch("/api/meeting/summarize", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        transcript: rawTranscript,
        language: el.minutesLangSelect?.value || "zh",
        title: el.meetingTitleInput?.value?.trim() || defaultMeetingTitle(),
        date: todayIsoDate(),
        context: el.contextInput?.value || "",
      }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      prog.fail();
      showAlert(data.error || `生成失败（HTTP ${res.status}）`);
      showToast(data.error || "生成总结失败", true, 2600);
      if (el.minutesStatusHint) {
        el.minutesStatusHint.textContent = `生成失败：${data.error || "请稍后重试"}`;
      }
      return;
    }

    if (el.minutesEditor) {
      el.minutesEditor.value = data.summary || "";
      el.minutesEditor.scrollTop = 0;
    }
    saveMeetingDraftNow();
    succeeded = true;
    prog.succeed("✅ 纪要整理完成！");
    if (el.minutesStatusHint) {
      const chunkNote =
        Number(data.chunk_count) > 1 ? `已分 ${data.chunk_count} 段完整汇总全会 · ` : "";
      el.minutesStatusHint.textContent = `✅ 纪要整理完成（${chunkNote}${data.model || "AI"}），点文本框可直接修改，再点下方按钮复制中文版、翻译英文或分享中英合集。`;
    }
    flashButtonDone(btn, "✅ 整理完成", 1600, origGenLabel);
    showToast("✅ 会议总结与待办整理完成！");
  } catch (err) {
    prog.fail();
    showAlert(`请求生成会议总结失败：${err.message}`);
    showToast(`生成失败：${err.message}`, true, 2600);
  } finally {
    if (btn) {
      btn.disabled = false;
      if (!succeeded) {
        btn.classList.remove("btn-done");
        btn.textContent = origGenLabel;
      }
    }
  }
}

function getCombinedExportMinutes() {
  const main = (el.minutesEditor?.value || "").trim();
  const en = (el.minutesEnEditor?.value || "").trim();
  if (main && en) {
    return `${main}\n\n---\n\n${en}`;
  }
  return main || en;
}

async function handleTranslateMinutesToEnglish() {
  const srcText = (el.minutesEditor?.value || "").trim();
  if (srcText.length < 5) {
    showToast("请先生成或输入中文会议总结，再点击翻译为英文", true, 2200);
    return;
  }

  const btn = el.translateMinutesBtn;
  const origTrLabel = "🌐 将上方总结翻译成英文版（发给美国同工）";
  if (btn) {
    btn.dataset.origLabel = origTrLabel;
    btn.disabled = true;
    btn.textContent = "⏳ 正在翻译成英文...";
  }
  const prog = startTaskProgress(
    el.translateProgressWrap,
    el.translateProgressFill,
    el.translateProgressPct,
    el.translateProgressLabel,
    "正在将会议总结翻译为英文..."
  );

  let succeeded = false;
  try {
    const res = await fetch("/api/meeting/translate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: srcText, target_language: "en" }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      prog.fail();
      showToast(data.error || `翻译失败（HTTP ${res.status}）`, true, 2400);
      return;
    }
    if (el.minutesEnEditor) {
      el.minutesEnEditor.value = data.translation || "";
    }
    el.minutesEnSection?.classList.remove("hidden");
    saveMeetingDraftNow();
    succeeded = true;
    prog.succeed("✅ 英文版翻译完成！");
    flashButtonDone(btn, "✅ 翻译完成", 1600, origTrLabel);
    showToast("✅ 英文版会议纪要已完成", false, 2000);
  } catch (err) {
    prog.fail();
    showToast(`翻译请求失败：${err.message}`, true, 2400);
  } finally {
    if (btn) {
      btn.disabled = false;
      if (!succeeded) {
        btn.classList.remove("btn-done");
        btn.textContent = origTrLabel;
      }
    }
  }
}

async function copyEnMinutes() {
  const text = (el.minutesEnEditor?.value || "").trim();
  if (!text) {
    showToast("英文版为空，请先点上方「🌐 将上方总结翻译成英文版」", true, 2400);
    return;
  }
  const ok = await copyTextReliable(text);
  if (ok) {
    flashButtonDone(el.copyEnMinutesBtn, "✅ 已复制英文版", 1400, "🇺🇸 复制英文版");
    showToast("✅ 英文版纪要已复制，可粘贴发给美国同工", false, 2200);
  } else {
    showToast("请长按英文框全选复制", true, 2400);
  }
}

async function copyBilingualMinutes() {
  const main = (el.minutesEditor?.value || "").trim();
  const en = (el.minutesEnEditor?.value || "").trim();
  if (!main && !en) {
    showToast("当前纪要为空，请先点「✨ 生成中文总结」", true, 2200);
    return;
  }
  if (main && !en && el.minutesLangSelect?.value !== "bilingual") {
    showToast("请先点上方「🌐 将上方总结翻译成英文版」再复制中英合集", true, 2500);
    return;
  }
  const combined = getCombinedExportMinutes();
  const ok = await copyTextReliable(combined);
  if (ok) {
    flashButtonDone(el.copyBilingualMinutesBtn, "✅ 已复制合集", 1400, "🇨🇳🇺🇸 复制中英合集");
    showToast("✅ 已复制中英合集，可直接粘贴到微信群", false, 2200);
  } else {
    showToast("复制受限，请手动选择复制", true, 2400);
  }
}

function buildSafeMinutesFilename() {
  const title = (el.meetingTitleInput?.value || "").trim() || defaultMeetingTitle();
  return title.replace(/[\\/:*?"<>|]+/g, "-").slice(0, 60) || `meeting-${todayIsoDate()}`;
}

async function copyTextReliable(text) {
  if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
      // Fall through to offscreen readonly textarea execCommand fallback
    }
  }
  try {
    const tmp = document.createElement("textarea");
    tmp.value = text;
    tmp.setAttribute("readonly", "");
    tmp.setAttribute("inputmode", "none");
    tmp.style.position = "fixed";
    tmp.style.top = "0";
    tmp.style.left = "-9999px";
    tmp.style.opacity = "0";
    document.body.appendChild(tmp);
    tmp.select();
    tmp.setSelectionRange(0, text.length);
    const ok = document.execCommand("copy");
    tmp.blur();
    tmp.remove();
    return Boolean(ok);
  } catch {
    return false;
  }
}

async function shareMinutes() {
  const main = (el.minutesEditor?.value || "").trim();
  const en = (el.minutesEnEditor?.value || "").trim();
  const text = getCombinedExportMinutes();
  if (!text) {
    showToast("请先点「✨ 生成中文总结」再分享中英合集", true, 2200);
    return;
  }
  const hasBilingual = Boolean((main && en) || el.minutesLangSelect?.value === "bilingual");
  const safeName = buildSafeMinutesFilename();
  const title = (el.meetingTitleInput?.value || "").trim() || defaultMeetingTitle();

  // WeChat rejects plain-text navigator.share({ title, text }) with "不支持的分享类型",
  // so package as a real .txt File which WeChat, AirDrop, Mail, WhatsApp & Files all support!
  try {
    if (typeof File !== "undefined" && navigator.share) {
      const txtFile = new File([text + "\n"], `${safeName}.txt`, { type: "text/plain" });
      if (typeof navigator.canShare === "function" && navigator.canShare({ files: [txtFile] })) {
        await navigator.share({ title, files: [txtFile] });
        flashButtonDone(el.shareMinutesBtn, "✅ 已分享", 1400, "🌐 分享中英合集");
        showToast(
          hasBilingual
            ? "✅ 已调起分享（中英合集文档，支持微信 / 邮件）"
            : "✅ 已调起分享（当前为中文版；如需中英合集请先点翻译成英文版）",
          false,
          2600
        );
        return;
      }
    }
  } catch (err) {
    if (err && err.name === "AbortError") return;
  }

  // Fallback: copy to clipboard so user can paste directly into WeChat
  await copyTextReliable(text);
  flashButtonDone(el.shareMinutesBtn, "✅ 已复制合集", 1400, "🌐 分享中英合集");
  showToast(
    hasBilingual
      ? "当前浏览器不支持文档分享，已复制中英合集，切到微信粘贴即可"
      : "当前浏览器不支持文档分享，已复制当前纪要，切到微信粘贴即可",
    false,
    2600
  );
}

async function copyMinutes() {
  const text = (el.minutesEditor?.value || "").trim();
  if (!text) {
    showToast("中文版为空，请先点「✨ 生成中文总结」", true, 2200);
    return;
  }
  const ok = await copyTextReliable(text);
  if (ok) {
    flashButtonDone(el.copyMinutesBtn, "✅ 已复制中文版", 1400, "🇨🇳 复制中文版");
    showToast("✅ 中文版纪要已复制，切到微信粘贴即可", false, 2200);
  } else {
    showToast("自动复制受限，请长按纪要框全选复制", true, 2500);
  }
}

function resetMeetingLog() {
  if (
    (state.meetingTurnOrder.length > 0 ||
      (el.minutesEditor?.value || "").trim() ||
      (el.rawTranscriptEditor?.value || "").trim()) &&
    !window.confirm("确定清空本次已记录的会议发言和纪要草稿，开始一场新会议吗？")
  ) {
    return;
  }
  state.meetingTurns.clear();
  state.meetingTurnOrder = [];
  state.rawTranscriptEdited = false;
  clearCaptions();
  if (el.meetingTitleInput) el.meetingTitleInput.value = defaultMeetingTitle();
  if (el.minutesEditor) el.minutesEditor.value = "";
  if (el.minutesEnEditor) el.minutesEnEditor.value = "";
  el.minutesEnSection?.classList.add("hidden");
  if (el.rawTranscriptEditor) el.rawTranscriptEditor.value = "";
  if (el.minutesStatusHint) {
    el.minutesStatusHint.textContent = "已清空，准备好记录新会议。";
  }
  updateTranscriptBadge();
  saveMeetingDraftNow();
  showToast("已清空本次会议记录", false, 2000);
}

function handleCapturedPcm(pcmBuffer, rms) {
  const pct = Math.min(100, Math.round((rms || 0) * 320));
  el.vuFill.style.width = `${pct}%`;
  el.vuPct.textContent = `${pct}%`;
  if (
    state.running &&
    !state.paused &&
    state.ws &&
    state.ws.readyState === WebSocket.OPEN &&
    pcmBuffer
  ) {
    state.ws.send(pcmBuffer);
  }
}

function attachScriptProcessorFallback(ctx, source) {
  const targetRate = 16000;
  const chunkSamples = 1600; // 100ms @ 16kHz
  const ratio = (ctx.sampleRate || 48000) / targetRate;
  let phase = 0;
  let outBuf = new Int16Array(chunkSamples);
  let writeIdx = 0;
  let sumSq = 0;
  let rmsCnt = 0;

  const proc = ctx.createScriptProcessor(4096, 1, 1);
  proc.onaudioprocess = (ev) => {
    const input = ev.inputBuffer.getChannelData(0);
    const len = input.length;
    for (let i = 0; i < len; i++) {
      sumSq += input[i] * input[i];
      rmsCnt++;
    }
    let pos = phase;
    while (pos < len) {
      const start = Math.floor(pos);
      const end = Math.min(len, Math.ceil(pos + ratio));
      let acc = 0;
      let cnt = 0;
      for (let k = Math.max(0, start); k < end; k++) {
        acc += input[k];
        cnt++;
      }
      const s = cnt > 0 ? acc / cnt : input[Math.min(len - 1, Math.max(0, start))];
      const clamped = Math.max(-1, Math.min(1, s));
      outBuf[writeIdx++] = clamped < 0 ? Math.round(clamped * 32768) : Math.round(clamped * 32767);
      if (writeIdx >= chunkSamples) {
        const rms = rmsCnt > 0 ? Math.sqrt(sumSq / rmsCnt) : 0;
        handleCapturedPcm(outBuf.buffer, rms);
        outBuf = new Int16Array(chunkSamples);
        writeIdx = 0;
        sumSq = 0;
        rmsCnt = 0;
      }
      pos += ratio;
    }
    phase = pos - len;
  };
  const silentGain = ctx.createGain();
  silentGain.gain.value = 0;
  source.connect(proc);
  proc.connect(silentGain);
  silentGain.connect(ctx.destination);
  return proc;
}

async function startMicCapture() {
  if (!navigator.mediaDevices || typeof navigator.mediaDevices.getUserMedia !== "function") {
    throw new Error("当前浏览器环境不支持麦克风 API（请确认网址是 https:// 开头，且用 Safari 或 Chrome 打开）");
  }

  ensureCaptureAudioSession();

  // Create AudioContext SYNCHRONOUSLY inside user tap before any await (critical for iOS Safari/Chrome!)
  const AudioCtx = window.AudioContext || window.webkitAudioContext;
  const ctx = new AudioCtx();
  const resumePromise = ctx.state === "suspended" ? ctx.resume().catch(() => {}) : null;

  await stopMicCapture();
  ensureCaptureAudioSession();

  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        channelCount: 1,
        echoCancellation: false,
        noiseSuppression: true,
        autoGainControl: true,
      },
      video: false,
    });
  } catch (firstErr) {
    // Fallback to plain `{ audio: true }` on phones that reject custom audio constraints
    if (firstErr && firstErr.name === "NotAllowedError") {
      await ctx.close().catch(() => {});
      throw new Error("麦克风权限被拒绝，请在浏览器地址栏或手机设置中允许本网站使用麦克风");
    }
    // If iOS AudioSession was still in "playback", force "auto" and retry capture
    if (typeof navigator !== "undefined" && navigator.audioSession) {
      try {
        navigator.audioSession.type = "auto";
      } catch {
        // Ignore
      }
    }
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true, video: false });
    } catch (secondErr) {
      await ctx.close().catch(() => {});
      throw secondErr;
    }
  }
  state.mediaStream = stream;

  if (resumePromise) {
    await resumePromise;
  }
  if (ctx.state === "suspended") {
    await ctx.resume().catch(() => {});
  }

  const source = ctx.createMediaStreamSource(stream);
  let node = null;
  if (ctx.audioWorklet && typeof ctx.audioWorklet.addModule === "function") {
    try {
      await ctx.audioWorklet.addModule("/static/audio-capture-worklet.js?v=4");
      const worklet = new AudioWorkletNode(ctx, "pcm-16k-capture", {
        processorOptions: { targetRate: 16000, chunkMs: 100 },
      });
      const silentGain = ctx.createGain();
      silentGain.gain.value = 0;
      source.connect(worklet);
      worklet.connect(silentGain);
      silentGain.connect(ctx.destination);
      worklet.port.onmessage = (event) => {
        const { pcm, rms } = event.data || {};
        handleCapturedPcm(pcm, rms);
      };
      node = worklet;
    } catch (workletErr) {
      console.warn("AudioWorklet unavailable on mobile browser, using ScriptProcessor fallback:", workletErr);
    }
  }

  if (!node) {
    node = attachScriptProcessorFallback(ctx, source);
  }

  state.captureCtx = ctx;
  state.workletNode = node;
}

async function stopMicCapture() {
  if (state.workletNode) {
    try {
      if (state.workletNode.port) state.workletNode.port.onmessage = null;
      if ("onaudioprocess" in state.workletNode) state.workletNode.onaudioprocess = null;
      state.workletNode.disconnect();
    } catch {
      // Ignore
    }
    state.workletNode = null;
  }
  if (state.mediaStream) {
    state.mediaStream.getTracks().forEach((t) => t.stop());
    state.mediaStream = null;
  }
  if (state.captureCtx) {
    await state.captureCtx.close().catch(() => {});
    state.captureCtx = null;
  }
  el.vuFill.style.width = "0%";
  el.vuPct.textContent = "0%";
}

function sendHostBroadcastJson(payload) {
  if (state.broadcastWs && state.broadcastWs.readyState === WebSocket.OPEN) {
    try {
      state.broadcastWs.send(JSON.stringify(payload));
    } catch {
      // Ignore
    }
  }
}

function openHostBroadcastUplink(meta) {
  closeHostBroadcastUplink(false);
  const proto = window.location.protocol === "https:" ? "wss" : "ws";
  const bws = new WebSocket(`${proto}://${window.location.host}/ws/broadcast`);
  bws.binaryType = "arraybuffer";
  state.broadcastWs = bws;

  bws.onopen = () => {
    sendHostBroadcastJson({
      type: "broadcast_start",
      model: meta.model,
      direction: meta.direction,
      transport: "webrtc",
      bible_version: meta.bibleVersion,
      scripture_passage: meta.scripturePassage,
      scripture_auto_detect: meta.scriptureAutoDetect,
    });
  };
  bws.onmessage = (event) => {
    if (typeof event.data !== "string") return;
    try {
      const msg = JSON.parse(event.data);
      if (msg.type === "listener_count") updateListenerCount(msg.count);
      else if (msg.type === "scripture_card") renderHostScriptureCard(msg);
      else if (msg.type === "scripture_clear") renderHostScriptureCard(null);
    } catch {
      // Ignore
    }
  };
}

function closeHostBroadcastUplink(notify = true) {
  if (!state.broadcastWs) return;
  const bws = state.broadcastWs;
  state.broadcastWs = null;
  if (notify && bws.readyState === WebSocket.OPEN) {
    try {
      bws.send(JSON.stringify({ type: "broadcast_stop" }));
    } catch {
      // Ignore
    }
  }
  try {
    bws.close();
  } catch {
    // Ignore
  }
}

async function startQwenWebRtcBroadcast() {
  const dirSpec = (state.config?.directions || []).find((d) => d.id === state.direction);
  const isMeeting = state.sceneMode === "meeting";
  const regId = state.config?.default_dashscope_region || "cn-beijing";
  const regSpec = (state.config?.dashscope_regions || []).find((r) => r.id === regId) || null;

  state.activeTransport = "webrtc";
  state.running = true;
  state.paused = false;
  state.startedAtMs = Date.now();
  clearInterval(state.timerHandle);
  state.timerHandle = setInterval(() => {
    if (state.startedAtMs) {
      el.timerText.textContent = formatClock(Date.now() - state.startedAtMs);
    }
  }, 1000);
  setUiState("connecting", "正在建立 Qwen3.8 WebRTC UDP 低延迟直连...");
  requestWakeLock();

  openHostBroadcastUplink({
    model: el.modelSelect.value,
    direction: state.direction,
    bibleVersion: el.bibleVersionSelect?.value || "ESV",
    scripturePassage: isMeeting ? "" : el.scripturePassageInput?.value || "",
    scriptureAutoDetect: !isMeeting,
  });

  const client = new QwenWebRtcClient({
    onStatus: (mode, message) => {
      if (mode === "live") {
        showAlert("");
        setUiState("live", "Qwen3.8 WebRTC 极速广播中（放桌中间即可）");
      } else if (mode === "connecting") {
        setUiState("connecting", message || "正在连接 Qwen3.8 WebRTC...");
      } else if (mode === "error") {
        showAlert(message || "Qwen WebRTC 连接异常");
      }
    },
    onVuLevel: (rms) => {
      const pct = Math.min(100, Math.round((rms || 0) * 320));
      el.vuFill.style.width = `${pct}%`;
      el.vuPct.textContent = `${pct}%`;
    },
    onInputTranscriptReplace: (turnId, confirmed, stash) => {
      recordMeetingTurn(turnId, "source", (confirmed || "") + (stash || ""), false);
      sendHostBroadcastJson({
        type: "input_transcript_replace",
        turn_id: turnId,
        text: confirmed || "",
        stash: stash || "",
      });
    },
    onOutputTranscriptReplace: (turnId, confirmed, stash) => {
      renderCaptionLine(turnId, confirmed, stash || "", false);
      recordMeetingTurn(turnId, "target", (confirmed || "") + (stash || ""), false);
      sendHostBroadcastJson({
        type: "output_transcript_replace",
        turn_id: turnId,
        text: confirmed || "",
        stash: stash || "",
      });
    },
    onOutputTranscriptDelta: (turnId, delta) => {
      renderCaptionLine(turnId, delta, "", true);
      recordMeetingTurn(turnId, "target", delta, true);
      sendHostBroadcastJson({
        type: "output_transcript",
        turn_id: turnId,
        text: delta || "",
      });
    },
    onTurnComplete: (turnId) => {
      const entry = state.entriesByTurn.get(`${state.sessionGen}:${Number(turnId)}`);
      if (entry && entry.stash) {
        entry.text = (entry.text + entry.stash).trim();
        entry.stash = "";
        entry.cSpan.textContent = entry.text;
        entry.sSpan.textContent = "";
      }
      saveMeetingDraftNow();
      sendHostBroadcastJson({ type: "turn_complete", turn_id: turnId });
    },
    onBroadcastAudio: (pcmBuffer) => {
      if (state.broadcastWs && state.broadcastWs.readyState === WebSocket.OPEN && pcmBuffer) {
        try {
          state.broadcastWs.send(pcmBuffer);
        } catch {
          // Ignore
        }
      }
    },
    onStats: (stats) => updateCost(stats),
    onError: (msg, fatal) => {
      showAlert(msg || "Qwen WebRTC 异常");
      if (fatal) stopBroadcast(false);
    },
  });
  client.setMuted(!el.monitorAudioToggle.checked);
  state.webrtcClient = client;

  await client.start({
    model: el.modelSelect.value,
    direction: state.direction,
    dashscopeRegion: regId,
    regionSpec: regSpec,
    qwenVoiceMode: "clone_once",
    qwenVadMode: "sermon_fast",
    glossary: isMeeting ? "" : dirSpec?.default_glossary || "",
    sermonContext: el.contextInput.value,
    bibleVersion: el.bibleVersionSelect?.value || "ESV",
    scripturePassage: isMeeting ? "" : el.scripturePassageInput?.value || "",
    saveTranscript: true,
    mixerCleanMode: false,
  });
}

async function startBroadcast() {
  showAlert("");
  savePrefs();
  state.sessionGen += 1;

  // Always use server-relayed WebSocket mode on Mobile /host:
  // iOS Safari/Chrome ignores HTMLAudioElement.volume=0 on WebRTC remote tracks (leaking audio
  // out of the host phone speaker with VoiceChat popping) and blocks createMediaStreamSource()
  // tapping of remote WebRTC tracks (starving /listen phones of audio).
  state.activeTransport = "websocket";

  if (el.monitorAudioToggle.checked) {
    await player.ensureReady();
    player.setMuted(false);
  }

  try {
    await startMicCapture();
  } catch (err) {
    const detail = err?.message || String(err || "未知错误");
    const errText = `无法启动手机麦克风：${detail}`;
    showAlert(errText);
    showToast(errText, true, 4000);
    await stopMicCapture();
    return;
  }

  state.running = true;
  state.paused = false;
  state.startedAtMs = Date.now();
  clearInterval(state.timerHandle);
  state.timerHandle = setInterval(() => {
    if (state.startedAtMs) {
      el.timerText.textContent = formatClock(Date.now() - state.startedAtMs);
    }
  }, 1000);

  setUiState("connecting", "正在连接云端实时同传引擎...");
  requestWakeLock();

  const proto = window.location.protocol === "https:" ? "wss" : "ws";
  const ws = new WebSocket(`${proto}://${window.location.host}/ws/translate`);
  ws.binaryType = "arraybuffer";
  state.ws = ws;

  ws.onopen = () => {
    const dirSpec = (state.config?.directions || []).find((d) => d.id === state.direction);
    const isMeeting = state.sceneMode === "meeting";
    ws.send(
      JSON.stringify({
        type: "start",
        model: el.modelSelect.value,
        direction: state.direction,
        scene_mode: state.sceneMode,
        glossary: isMeeting ? "" : dirSpec?.default_glossary || "",
        rules: isMeeting ? dirSpec?.meeting_rules || "" : dirSpec?.default_rules || "",
        sermon_context: el.contextInput.value,
        bible_version: el.bibleVersionSelect?.value || "ESV",
        scripture_passage: isMeeting ? "" : el.scripturePassageInput?.value || "",
        scripture_auto_detect: !isMeeting,
        echo_target_language: false,
        qwen_voice_mode: "clone_once",
        qwen_vad_mode: "sermon_fast",
        save_transcript: true,
        mute_soundbooth_audio: !el.monitorAudioToggle.checked,
      })
    );
  };

  ws.onmessage = (event) => {
    if (event.data instanceof ArrayBuffer) {
      if (el.monitorAudioToggle.checked) {
        player.enqueuePcm16(event.data, state.activeAudioTurnId, 24000);
      }
      return;
    }
    let msg;
    try {
      msg = JSON.parse(event.data);
    } catch {
      return;
    }

    if (msg.type === "listener_count") {
      updateListenerCount(msg.count);
    } else if (msg.type === "audio_turn") {
      state.activeAudioTurnId = msg.turn_id;
    } else if (msg.type === "status") {
      if (msg.stats) updateCost(msg.stats);
      if (msg.state === "live") {
        showAlert("");
        setUiState("live", "正在实时广播给扫码听众（放桌中间即可）");
      } else if (msg.state === "paused") {
        setUiState("paused", "已暂停收音（唱诗/祷告中）");
      } else if (msg.state === "stopped") {
        stopBroadcast(false);
      }
    } else if (msg.type === "input_transcript" && msg.turn_id !== undefined) {
      recordMeetingTurn(msg.turn_id, "source", msg.text, true);
    } else if (msg.type === "input_transcript_replace" && msg.turn_id !== undefined) {
      recordMeetingTurn(msg.turn_id, "source", (msg.text || "") + (msg.stash || ""), false);
    } else if (msg.type === "output_transcript" && msg.turn_id !== undefined) {
      renderCaptionLine(msg.turn_id, msg.text, "", true);
      recordMeetingTurn(msg.turn_id, "target", msg.text, true);
    } else if (msg.type === "output_transcript_replace" && msg.turn_id !== undefined) {
      renderCaptionLine(msg.turn_id, msg.text, msg.stash || "", false);
      recordMeetingTurn(msg.turn_id, "target", (msg.text || "") + (msg.stash || ""), false);
    } else if (msg.type === "turn_complete" && msg.turn_id !== undefined) {
      const entry = state.entriesByTurn.get(`${state.sessionGen}:${Number(msg.turn_id)}`);
      if (entry && entry.stash) {
        entry.text = (entry.text + entry.stash).trim();
        entry.stash = "";
        entry.cSpan.textContent = entry.text;
        entry.sSpan.textContent = "";
      }
      saveMeetingDraftNow();
    } else if (msg.type === "stats" && msg.stats) {
      updateCost(msg.stats);
    } else if (msg.type === "scripture_card") {
      renderHostScriptureCard(msg);
    } else if (msg.type === "scripture_clear") {
      renderHostScriptureCard(null);
    } else if (msg.type === "error") {
      showAlert(msg.message || "同传连接异常");
      if (msg.fatal) {
        stopBroadcast(false);
      }
    }
  };

  ws.onclose = (ev) => {
    if (ev.code === 4403) {
      showAlert("主持登录已失效，请重新输入主持人口令。");
      showAuthGate();
    }
    if (state.running) {
      stopBroadcast(false);
    }
  };
}

function updateCost(stats) {
  const sym = stats.currency_symbol || "¥";
  const val = Number(stats.estimated_cost || 0);
  el.costText.textContent = `${sym}${val.toFixed(3)}`;
}

function togglePause() {
  if (!state.running) return;
  if (state.activeTransport === "webrtc" && state.webrtcClient) {
    state.paused = !state.paused;
    state.webrtcClient.setPaused(state.paused);
    sendHostBroadcastJson({ type: "pause_state", paused: state.paused });
    setUiState(
      state.paused ? "paused" : "live",
      state.paused ? "已暂停收音（休会/祷告中）" : "已恢复 WebRTC 实时广播"
    );
    return;
  }
  if (!state.ws || state.ws.readyState !== WebSocket.OPEN) return;
  state.paused = !state.paused;
  state.ws.send(JSON.stringify({ type: state.paused ? "pause" : "resume" }));
  setUiState(
    state.paused ? "paused" : "live",
    state.paused ? "已暂停收音（休会/祷告中）" : "已恢复小组实时广播"
  );
}

async function stopBroadcast(notify = true) {
  state.running = false;
  state.paused = false;
  clearInterval(state.timerHandle);
  state.timerHandle = null;
  releaseWakeLock();
  player.clearQueue();
  renderHostScriptureCard(null);
  closeHostBroadcastUplink(notify);
  if (state.webrtcClient) {
    const rtc = state.webrtcClient;
    state.webrtcClient = null;
    await rtc.stop().catch(() => {});
  }
  await stopMicCapture();

  if (state.ws) {
    const ws = state.ws;
    state.ws = null;
    if (notify && ws.readyState === WebSocket.OPEN) {
      try {
        ws.send(JSON.stringify({ type: "stop" }));
      } catch {
        // Ignore
      }
    }
    try {
      ws.close();
    } catch {
      // Ignore
    }
  }
  saveMeetingDraftNow();
  if (state.meetingTurnOrder.length > 0 && el.minutesStatusHint) {
    el.minutesStatusHint.textContent = `会议已暂停/停止（共记录 ${state.meetingTurnOrder.length} 句发言），点击上方「✨ 生成总结与待办」即可整理今日纪要！`;
  }
  setUiState("idle", "已停止，随时可重新开始");
}

async function shareListenLink() {
  const shareText = state.roomPin
    ? `点击链接戴耳机收听实时同声传译（口令：${state.roomPin}）`
    : "点击链接戴耳机收听实时同声传译 · Tap to listen to live interpretation";

  if (navigator.share) {
    try {
      await navigator.share({
        title: "实时同声传译 · Live Interpretation",
        text: shareText,
        url: state.listenUrl,
      });
      return;
    } catch {
      // User canceled share sheet
      return;
    }
  }

  try {
    await navigator.clipboard.writeText(state.listenUrl);
    showAlert(`已复制收听链接：${state.listenUrl}`, "info");
  } catch {
    showAlert(`请手动复制链接：${state.listenUrl}`, "info");
  }
}

async function saveRoomPin() {
  const pin = el.roomPinInput.value.trim();
  try {
    const res = await fetch("/api/broadcast/settings", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ room_pin: pin }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      showAlert(data.error || "保存口令失败");
      return;
    }
    showAlert(pin ? `听众房间口令已更新为 ${pin}` : "已切换为免密扫码直进", "info");
    updateQrDisplay(data.effective_listen_url, data.room_pin || "");
  } catch (err) {
    showAlert(`保存失败：${err.message}`);
  }
}

function showAuthGate(errText = "") {
  el.authGate.classList.remove("hidden");
  if (errText) {
    el.authError.textContent = errText;
    el.authError.classList.remove("hidden");
  } else {
    el.authError.classList.add("hidden");
  }
  el.hostPinInput.focus();
}

function hideAuthGate() {
  el.authGate.classList.add("hidden");
  el.authError.classList.add("hidden");
}

async function loadAuthorizedWorkspace() {
  hideAuthGate();
  el.logoutBtn.classList.toggle("hidden", state.isLocal);

  const res = await fetch("/api/config");
  if (!res.ok) {
    showAuthGate("请重新验证主持人口令");
    return;
  }
  const cfg = await res.json();
  state.config = cfg;

  const prefs = loadPrefs();
  el.modelSelect.innerHTML = "";
  for (const m of cfg.models || []) {
    const opt = document.createElement("option");
    opt.value = m.id;
    // Concise mobile labels so Chrome never widens the dropdown past narrow phone viewports
    if (m.id === "gemini-3.5-live-translate-preview") {
      opt.textContent = "Gemini 3.5（默认 · Google Live）";
    } else if (m.id === "qwen3.8-livetranslate-flash-realtime") {
      opt.textContent = "Qwen3.8（阿里百炼）";
    } else {
      opt.textContent = m.label;
    }
    el.modelSelect.appendChild(opt);
  }
  const validIds = new Set((cfg.models || []).map((m) => m.id));
  // Mobile /host defaults to Gemini 3.5 (falls back to Qwen3.8 only if Gemini key is absent)
  const smartDefault =
    validIds.has("gemini-3.5-live-translate-preview") &&
    (cfg.has_env_gemini_key || !cfg.has_env_dashscope_key)
      ? "gemini-3.5-live-translate-preview"
      : validIds.has("qwen3.8-livetranslate-flash-realtime")
        ? "qwen3.8-livetranslate-flash-realtime"
        : cfg.default_model;
  el.modelSelect.value =
    prefs.model && validIds.has(prefs.model) ? prefs.model : smartDefault;

  setDirection(prefs.direction || cfg.default_direction || "zh-en");
  setSceneMode(prefs.sceneMode || "meeting", false);
  if (el.bibleVersionSelect) {
    const versions =
      Array.isArray(cfg.bible_versions) && cfg.bible_versions.length > 0
        ? cfg.bible_versions
        : FALLBACK_BIBLE_VERSIONS;
    el.bibleVersionSelect.innerHTML = "";
    const validBv = new Set();
    for (const bv of versions) {
      validBv.add(bv.id);
      const opt = document.createElement("option");
      opt.value = bv.id;
      opt.textContent = bv.label;
      el.bibleVersionSelect.appendChild(opt);
    }
    const desiredBv = prefs.bibleVersion || cfg.default_bible_version || "ESV";
    el.bibleVersionSelect.value = validBv.has(desiredBv) ? desiredBv : "ESV";
  }
  if (el.scripturePassageInput) {
    el.scripturePassageInput.value = prefs.scripturePassage || "";
  }
  el.contextInput.value = prefs.context || "";

  await refreshBroadcastStatus();
  clearInterval(state.pollHandle);
  state.pollHandle = setInterval(refreshBroadcastStatus, 4000);
}

async function init() {
  ensureCaptureAudioSession();
  // Bind events
  el.dirZhEnBtn.addEventListener("click", () => setDirection("zh-en"));
  el.dirEnZhBtn.addEventListener("click", () => setDirection("en-zh"));
  el.sceneSermonBtn?.addEventListener("click", () => setSceneMode("sermon"));
  el.sceneMeetingBtn?.addEventListener("click", () => setSceneMode("meeting"));
  el.modelSelect.addEventListener("change", () => {
    updateSceneHint();
    savePrefs();
  });
  el.contextInput.addEventListener("change", savePrefs);
  if (el.bibleVersionSelect) {
    el.bibleVersionSelect.addEventListener("change", savePrefs);
  }
  if (el.scripturePassageInput) {
    el.scripturePassageInput.addEventListener("change", savePrefs);
  }
  if (el.dismissHostScriptureBtn) {
    el.dismissHostScriptureBtn.addEventListener("click", async () => {
      renderHostScriptureCard(null);
      try {
        await fetch("/api/scripture/clear", { method: "POST" });
      } catch {
        // Ignore
      }
    });
  }

  el.startBtn.addEventListener("click", startBroadcast);
  el.pauseBtn.addEventListener("click", togglePause);
  el.stopBtn.addEventListener("click", () => stopBroadcast(true));
  el.clearCaptionsBtn.addEventListener("click", clearCaptions);
  el.savePinBtn.addEventListener("click", saveRoomPin);

  el.generateMinutesBtn?.addEventListener("click", handleGenerateMinutes);
  el.translateMinutesBtn?.addEventListener("click", handleTranslateMinutesToEnglish);
  el.hideMinutesEnBtn?.addEventListener("click", () => {
    el.minutesEnSection?.classList.add("hidden");
  });
  el.copyEnMinutesBtn?.addEventListener("click", copyEnMinutes);
  el.copyBilingualMinutesBtn?.addEventListener("click", copyBilingualMinutes);
  el.shareMinutesBtn?.addEventListener("click", shareMinutes);
  el.copyMinutesBtn?.addEventListener("click", copyMinutes);
  el.resetMeetingLogBtn?.addEventListener("click", resetMeetingLog);
  el.minutesEditor?.addEventListener("input", scheduleSaveMeetingDraft);
  el.minutesEnEditor?.addEventListener("input", scheduleSaveMeetingDraft);
  el.meetingTitleInput?.addEventListener("input", scheduleSaveMeetingDraft);
  el.minutesLangSelect?.addEventListener("change", saveMeetingDraftNow);
  el.rawTranscriptDetails?.addEventListener("toggle", () => {
    if (el.rawTranscriptDetails.open && !state.rawTranscriptEdited && el.rawTranscriptEditor) {
      el.rawTranscriptEditor.value = buildFormattedRawTranscript();
    }
  });
  el.transcriptCountBadge?.addEventListener("click", () => {
    if (!el.rawTranscriptDetails) return;
    el.rawTranscriptDetails.open = !el.rawTranscriptDetails.open;
    if (el.rawTranscriptDetails.open) {
      if (!state.rawTranscriptEdited && el.rawTranscriptEditor) {
        el.rawTranscriptEditor.value = buildFormattedRawTranscript();
      }
      el.rawTranscriptDetails.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
  });
  el.rawTranscriptEditor?.addEventListener("input", () => {
    state.rawTranscriptEdited = true;
    updateTranscriptBadge();
    scheduleSaveMeetingDraft();
  });
  el.syncRawTranscriptBtn?.addEventListener("click", () => {
    state.rawTranscriptEdited = false;
    if (el.rawTranscriptEditor) {
      el.rawTranscriptEditor.value = buildFormattedRawTranscript();
    }
    updateTranscriptBadge();
    saveMeetingDraftNow();
    showToast("已恢复为自动记录的完整原话", false, 2000);
  });
  loadMeetingDraft();

  el.monitorAudioToggle.addEventListener("change", async () => {
    const enabled = el.monitorAudioToggle.checked;
    if (state.webrtcClient) {
      state.webrtcClient.setMuted(!enabled);
    }
    if (enabled) {
      await player.ensureReady();
      player.setMuted(false);
    } else {
      player.setMuted(true);
      player.clearQueue();
    }
    if (state.ws && state.ws.readyState === WebSocket.OPEN) {
      state.ws.send(JSON.stringify({ type: "set_monitor_audio", enabled }));
    }
  });

  const openQr = () => el.qrModal.classList.remove("hidden");
  const closeQr = () => el.qrModal.classList.add("hidden");
  el.headerQrBtn.addEventListener("click", openQr);
  el.expandQrBtn.addEventListener("click", openQr);
  el.closeQrModalBtn.addEventListener("click", closeQr);
  el.qrModal.addEventListener("click", (e) => {
    if (e.target === el.qrModal) closeQr();
  });
  el.shareLinkBtn.addEventListener("click", shareListenLink);
  el.modalShareBtn.addEventListener("click", shareListenLink);

  el.authForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const pin = el.hostPinInput.value.trim();
    if (!pin) return;
    try {
      const res = await fetch("/api/host/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ pin }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        showAuthGate(data.error || "口令不正确");
        return;
      }
      el.hostPinInput.value = "";
      await loadAuthorizedWorkspace();
    } catch (err) {
      showAuthGate(`登录失败：${err.message}`);
    }
  });

  el.logoutBtn.addEventListener("click", async () => {
    await stopBroadcast(true);
    await fetch("/api/host/logout", { method: "POST" }).catch(() => {});
    showAuthGate();
  });

  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") {
      ensureCaptureAudioSession();
      if (state.running) {
        requestWakeLock();
      }
    }
  });

  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  }

  // Check cloud host authorization
  const statusRes = await fetch("/api/host/status");
  const status = await statusRes.json();
  state.isLocal = Boolean(status.is_local);

  if (status.authorized) {
    await loadAuthorizedWorkspace();
  } else {
    if (!status.host_pin_configured) {
      el.authDesc.textContent =
        "云端尚未设置 HOST_PIN 环境变量。请先在部署平台（Render / Railway / Fly.io）添加 HOST_PIN 后刷新此页面。";
    }
    showAuthGate();
  }
}

init().catch((err) => {
  showAlert(`页面初始化失败：${err.message}`);
});
