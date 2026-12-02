import { Pcm24kPlayer } from "/static/audio-player.js?v=7";

const PREFS_KEY = "sermon_mobile_host_prefs_v2";
const PREV_PREFS_KEY = "sermon_mobile_host_prefs_v1";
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
  minutesStatusHint: document.getElementById("minutesStatusHint"),
  minutesEditor: document.getElementById("minutesEditor"),
  shareMinutesBtn: document.getElementById("shareMinutesBtn"),
  copyMinutesBtn: document.getElementById("copyMinutesBtn"),
  downloadMinutesBtn: document.getElementById("downloadMinutesBtn"),
  copyRawTranscriptBtn: document.getElementById("copyRawTranscriptBtn"),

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
  sceneMode: "sermon",
  running: false,
  paused: false,
  ws: null,
  captureCtx: null,
  mediaStream: null,
  workletNode: null,
  wakeLock: null,
  timerHandle: null,
  startedAtMs: null,
  pollHandle: null,

  listenUrl: `${window.location.origin}/listen`,
  roomPin: "",
  sessionGen: 0,
  activeAudioTurnId: null,
  entriesByTurn: new Map(),
  turnOrder: [],

  // Full chronological meeting record for Deacon Board summary & action items (never truncated at 40)
  meetingTurns: new Map(),
  meetingTurnOrder: [],
  meetingSaveTimer: null,
};

const player = new Pcm24kPlayer({
  lookaheadSeconds: 0.24,
  maxBufferSeconds: 12.0,
  enableKeepAlive: true,
});

function loadPrefs() {
  try {
    const raw = localStorage.getItem(PREFS_KEY);
    if (raw) return JSON.parse(raw);
    const prevRaw = localStorage.getItem(PREV_PREFS_KEY);
    if (prevRaw) {
      const prev = JSON.parse(prevRaw);
      // Migrate preferences while letting the new Qwen3.8 default model take effect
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

function renderHostScriptureCard(card) {
  if (!el.hostScriptureCard) return;
  if (!card || !card.text) {
    el.hostScriptureCard.classList.add("hidden");
    return;
  }
  el.hostScriptureRef.textContent = card.reference || "";
  el.hostScriptureVer.textContent = card.version || "ESV";
  el.hostScriptureText.textContent = card.text || "";
  el.hostScriptureCard.classList.remove("hidden");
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
        ? "多人会议（Qwen3.8）：自动跟随不同发言人变声 + 多人断句，关闭圣经卡片与神学词表（英文发言不反向翻中文）。"
        : "多人会议（Gemini 3.5）：口语会议模式，美方偶尔说英文时自动静音不复述，关闭圣经卡片（固定单一译员音色）。";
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

function updateTranscriptBadge() {
  if (!el.transcriptCountBadge) return;
  el.transcriptCountBadge.textContent = `已记 ${state.meetingTurnOrder.length} 句`;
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
        title: el.meetingTitleInput?.value || "",
        language: el.minutesLangSelect?.value || "bilingual",
        minutes: el.minutesEditor?.value || "",
        turns,
      })
    );
  } catch {
    // Ignore storage quota errors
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
    if (el.minutesLangSelect && saved.language) {
      el.minutesLangSelect.value = saved.language;
    }
    if (el.minutesEditor && saved.minutes) {
      el.minutesEditor.value = saved.minutes;
    }
    if (Array.isArray(saved.turns)) {
      state.meetingTurns.clear();
      state.meetingTurnOrder = [];
      for (const item of saved.turns) {
        if (!item || !item.key) continue;
        state.meetingTurns.set(item.key, {
          time: item.time || "",
          source: item.source || "",
          target: item.target || "",
        });
        state.meetingTurnOrder.push(item.key);
      }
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

async function handleGenerateMinutes() {
  const rawTranscript = buildFormattedRawTranscript();
  if (rawTranscript.length < 10) {
    showAlert("目前还没有足够的会议发言记录，请先开始会议同传，等大家发言后再点「生成总结与待办」。");
    return;
  }

  const btn = el.generateMinutesBtn;
  if (btn) {
    btn.disabled = true;
    btn.textContent = "⏳ 整理纪要中...";
  }
  if (el.minutesStatusHint) {
    el.minutesStatusHint.textContent = `正在根据已记录的 ${state.meetingTurnOrder.length} 句发言提炼会议总结与待办事项...`;
  }
  showAlert("");

  try {
    const res = await fetch("/api/meeting/summarize", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        transcript: rawTranscript,
        language: el.minutesLangSelect?.value || "bilingual",
        title: el.meetingTitleInput?.value?.trim() || defaultMeetingTitle(),
        date: todayIsoDate(),
        context: el.contextInput?.value || "",
      }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      showAlert(data.error || `生成失败（HTTP ${res.status}）`);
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
    if (el.minutesStatusHint) {
      el.minutesStatusHint.textContent = `✅ 已生成会议总结与待办（${data.model || "AI"}），你可以直接点击下方文本框修改，再一键转发或保存。`;
    }
    showAlert("✅ 会议总结与待办事项已生成，可直接修改并一键转发！", "info");
  } catch (err) {
    showAlert(`请求生成会议总结失败：${err.message}`);
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = "✨ 生成总结与待办";
    }
  }
}

async function shareMinutes() {
  const text = (el.minutesEditor?.value || "").trim();
  if (!text) {
    showAlert("请先点击「✨ 生成总结与待办」，或在文本框中输入纪要内容。");
    return;
  }
  const title = (el.meetingTitleInput?.value || "").trim() || defaultMeetingTitle();
  if (navigator.share) {
    try {
      await navigator.share({ title, text });
      return;
    } catch (err) {
      if (err && err.name === "AbortError") return;
    }
  }
  await copyMinutes();
}

async function copyMinutes() {
  const text = (el.minutesEditor?.value || "").trim();
  if (!text) {
    showAlert("当前纪要为空，请先点击「✨ 生成总结与待办」。");
    return;
  }
  try {
    await navigator.clipboard.writeText(text);
    showAlert("✅ 已复制会议总结与待办到剪贴板，可直接粘贴到微信群或邮件。", "info");
  } catch {
    el.minutesEditor?.select();
    document.execCommand?.("copy");
    showAlert("✅ 已尝试复制会议纪要，若未成功可长按文本框全选复制。", "info");
  }
}

function downloadMinutesFile() {
  const text = (el.minutesEditor?.value || "").trim();
  if (!text) {
    showAlert("当前纪要为空，请先点击「✨ 生成总结与待办」。");
    return;
  }
  const title = (el.meetingTitleInput?.value || "").trim() || defaultMeetingTitle();
  const safeName = title.replace(/[\\/:*?"<>|]+/g, "-").slice(0, 60) || `meeting-${todayIsoDate()}`;
  const blob = new Blob([text + "\n"], { type: "text/markdown;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `${safeName}.md`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
  showAlert(`💾 已保存文件：${safeName}.md`, "info");
}

async function copyRawTranscript() {
  const raw = buildFormattedRawTranscript();
  if (!raw) {
    showAlert("目前还没有会议发言原记录。");
    return;
  }
  try {
    await navigator.clipboard.writeText(raw);
    showAlert(`✅ 已复制全部 ${state.meetingTurnOrder.length} 句会议原始双语记录。`, "info");
  } catch {
    showAlert("复制原记录失败，请检查浏览器剪贴板权限。");
  }
}

function resetMeetingLog() {
  if (
    (state.meetingTurnOrder.length > 0 || (el.minutesEditor?.value || "").trim()) &&
    !window.confirm("确定清空本次已记录的会议发言和纪要草稿，开始一场新会议吗？")
  ) {
    return;
  }
  state.meetingTurns.clear();
  state.meetingTurnOrder = [];
  clearCaptions();
  if (el.meetingTitleInput) el.meetingTitleInput.value = defaultMeetingTitle();
  if (el.minutesEditor) el.minutesEditor.value = "";
  if (el.minutesStatusHint) {
    el.minutesStatusHint.textContent = "已清空，准备好记录新会议。";
  }
  updateTranscriptBadge();
  saveMeetingDraftNow();
}

async function startMicCapture() {
  // Table pickup mode: AGC + noiseSuppression boost voices sitting around a small-group table
  // while echoCancellation=false preserves natural voice tone (host speaker is muted by default)
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: {
      channelCount: 1,
      echoCancellation: false,
      noiseSuppression: true,
      autoGainControl: true,
    },
    video: false,
  });
  state.mediaStream = stream;

  const AudioCtx = window.AudioContext || window.webkitAudioContext;
  const ctx = new AudioCtx();
  if (ctx.state === "suspended") {
    await ctx.resume();
  }
  await ctx.audioWorklet.addModule("/static/audio-capture-worklet.js?v=4");
  const source = ctx.createMediaStreamSource(stream);
  const worklet = new AudioWorkletNode(ctx, "pcm-16k-capture", {
    processorOptions: { targetRate: 16000, chunkMs: 100 },
  });
  // Keep worklet clocked reliably on both iOS Safari and Android Chrome
  const silentGain = ctx.createGain();
  silentGain.gain.value = 0;
  source.connect(worklet);
  worklet.connect(silentGain);
  silentGain.connect(ctx.destination);

  worklet.port.onmessage = (event) => {
    const { pcm, rms } = event.data || {};
    const pct = Math.min(100, Math.round((rms || 0) * 320));
    el.vuFill.style.width = `${pct}%`;
    el.vuPct.textContent = `${pct}%`;
    if (
      state.running &&
      !state.paused &&
      state.ws &&
      state.ws.readyState === WebSocket.OPEN &&
      pcm
    ) {
      state.ws.send(pcm);
    }
  };

  state.captureCtx = ctx;
  state.workletNode = worklet;
}

async function stopMicCapture() {
  if (state.workletNode) {
    state.workletNode.port.onmessage = null;
    state.workletNode.disconnect();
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

async function startBroadcast() {
  showAlert("");
  savePrefs();
  state.sessionGen += 1;

  if (el.monitorAudioToggle.checked) {
    await player.ensureReady();
    player.setMuted(false);
  }

  try {
    await startMicCapture();
  } catch (err) {
    showAlert(`无法启动手机麦克风（请确认页面使用 HTTPS 并允许麦克风权限）：${err.message}`);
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
        qwen_voice_mode: isMeeting ? "clone_always" : "clone_once",
        qwen_vad_mode: isMeeting ? "speaker_fast" : "sermon_fast",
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
  if (!state.running || !state.ws || state.ws.readyState !== WebSocket.OPEN) return;
  state.paused = !state.paused;
  state.ws.send(JSON.stringify({ type: state.paused ? "pause" : "resume" }));
  setUiState(
    state.paused ? "paused" : "live",
    state.paused ? "已暂停收音（唱诗/祷告中）" : "已恢复小组实时广播"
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
    if (m.id === "qwen3.8-livetranslate-flash-realtime") {
      opt.textContent = "Qwen3.8（默认 · 阿里百炼）";
    } else if (m.id === "gemini-3.5-live-translate-preview") {
      opt.textContent = "Gemini 3.5（Google Live）";
    } else {
      opt.textContent = m.label;
    }
    el.modelSelect.appendChild(opt);
  }
  const validIds = new Set((cfg.models || []).map((m) => m.id));
  // Mobile /host defaults to Qwen3.8 (falls back to Gemini only if DashScope key is absent)
  const smartDefault =
    validIds.has("qwen3.8-livetranslate-flash-realtime") &&
    (cfg.has_env_dashscope_key || !cfg.has_env_gemini_key)
      ? "qwen3.8-livetranslate-flash-realtime"
      : validIds.has("gemini-3.5-live-translate-preview")
        ? "gemini-3.5-live-translate-preview"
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
  el.shareMinutesBtn?.addEventListener("click", shareMinutes);
  el.copyMinutesBtn?.addEventListener("click", copyMinutes);
  el.downloadMinutesBtn?.addEventListener("click", downloadMinutesFile);
  el.copyRawTranscriptBtn?.addEventListener("click", copyRawTranscript);
  el.resetMeetingLogBtn?.addEventListener("click", resetMeetingLog);
  el.minutesEditor?.addEventListener("input", scheduleSaveMeetingDraft);
  el.meetingTitleInput?.addEventListener("input", scheduleSaveMeetingDraft);
  el.minutesLangSelect?.addEventListener("change", saveMeetingDraftNow);
  loadMeetingDraft();

  el.monitorAudioToggle.addEventListener("change", async () => {
    const enabled = el.monitorAudioToggle.checked;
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
    if (document.visibilityState === "visible" && state.running) {
      requestWakeLock();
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
