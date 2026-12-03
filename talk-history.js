// History is read from the local workbench, so reinstalling or changing its port keeps the same files.
const TalkHistory = (() => {
  const home = "/api/talk-history/";
  const id = name => document.getElementById(name);
  const say = (en, zh) => document.documentElement.lang.startsWith("zh") ? zh : en;
  const uid = value => typeof value === "string" && /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i.test(value);
  let sessions = [], selected = null, liveId = null, liveInfo = null;
  let listVersion = 0, detailVersion = 0, playVersion = 0;
  let audioURL, playing, playbackRequest, listState = "", detailState = "";
  const formatDate = (value, options) => new Intl.DateTimeFormat(document.documentElement.lang, options).format(new Date(value));
  function dayKey(value) {
    const d = new Date(value);
    return [d.getFullYear(), String(d.getMonth() + 1).padStart(2, "0"), String(d.getDate()).padStart(2, "0")].join("-");
  }
  function duration(ms) {
    const seconds = Math.floor(ms / 1000);
    return Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0");
  }

  async function post(path, data = {}, signal) {
    const res = await fetch(home + path, {method:"POST", headers:{"Content-Type":"application/json"},
      mode:"same-origin", redirect:"error", cache:"no-store", body:JSON.stringify(data), signal});
    if (!res.ok) throw new Error("Local archive request failed");
    return res;
  }
  async function json(path) {
    const obj = await (await post(path)).json();
    if (obj.ok !== true) throw new Error("Invalid local archive response");
    return obj;
  }
  function stop() {
    ++playVersion;
    if (playbackRequest) playbackRequest.abort();
    playbackRequest = null;
    if (playing) {
      const audio = playing.querySelector("audio");
      audio.pause();
      audio.removeAttribute("src");
      audio.load();
      playing.hidden = true;
      playing = null;
    }
    if (audioURL) URL.revokeObjectURL(audioURL);
    audioURL = null;
  }
  async function play(archiveId, range, host, label) {
    stop();
    if (!uid(archiveId) || !range) return;
    const version = playVersion;
    playing = host;
    const audio = host.querySelector("audio"), status = host.querySelector("p");
    host.hidden = false;
    audio.hidden = true;
    if (id("talk-start").hidden) {
      status.textContent = say("End the live conversation before playing a recording.", "请先结束当前自由对话，再播放录音。");
      return;
    }
    status.textContent = say("Loading recording…", "正在读取本机录音…");
    playbackRequest = new AbortController();
    try {
      const res = await post(archiveId + "/audio", range, playbackRequest.signal);
      if (res.headers.get("Content-Type")?.split(";")[0] !== "audio/wav") throw new Error("Invalid recording");
      const data = await res.blob();
      if (version !== playVersion) return;
      if (data.size <= 44) throw new Error("Empty recording");
      audioURL = URL.createObjectURL(data);
      audio.src = audioURL;
      audio.hidden = false;
      audio.setAttribute("aria-label", label);
      status.textContent = label;
      try { await audio.play(); } catch (error) {
        if (version !== playVersion) return;
        if (error.name !== "NotAllowedError") throw error;
        status.textContent = label + " · " + say("Press play to listen.", "点播放按钮收听。");
      }
    } catch {
      if (version === playVersion) {
        audio.hidden = true;
        status.textContent = say("Recording unavailable. Refresh the history and try again.", "暂时无法回听，请刷新历史记录后重试。");
      }
    }
  }
  function addReplay(parent, anchor, session, host) {
    const turn = session?.turns?.find(x => x.id === anchor?.turnId);
    if (!turn || !Number.isSafeInteger(turn.startMs) || !Number.isSafeInteger(turn.endMs) ||
        turn.startMs < 0 || turn.endMs <= turn.startMs || turn.endMs > session.durationMs) return false;
    const relative = Number.isSafeInteger(anchor.startMs) && Number.isSafeInteger(anchor.endMs) &&
      anchor.startMs >= 0 && anchor.endMs > anchor.startMs && anchor.endMs <= turn.endMs - turn.startMs;
    const startMs = turn.startMs + (relative ? anchor.startMs : 0);
    const endMs = relative ? turn.startMs + anchor.endMs : turn.endMs;
    const button = document.createElement("button");
    button.type = "button";
    button.className = "historyReplay";
    const label = relative ? say("Replay sentence (approx.)", "回听这句话（约）") : say("Replay this turn", "回听这段发言");
    const stamp = ms => duration(ms) + "." + Math.floor(ms % 1000 / 100);
    button.textContent = label + " · " + stamp(startMs) + "–" + stamp(endMs);
    const range = {track:"learner", startMs, endMs};
    button.onclick = () => play(session.id, range, host, button.textContent);
    parent.append(button);
    return true;
  }
  function renderDetail() {
    const area = id("historyReport");
    area.replaceChildren();
    id("historyDetail").hidden = !selected;
    if (!selected) return;
    id("historyPlayFull").textContent = say("Play conversation", "播放整段对话") + " · " + duration(selected.durationMs);
    id("historyPlayFull").disabled = selected.durationMs <= 0;
    let unmapped = false;
    const ok = TalkReview.drawSaved(area, selected.review, (parent, anchor) => {
      if (!addReplay(parent, anchor, selected, id("talk-saved-playback"))) unmapped = true;
    });
    if (ok && unmapped) {
      const note = document.createElement("p");
      note.textContent = say("For suggestions without a timestamp, use Play conversation.", "没有定位到原声的建议，可以点「播放整段对话」回听。");
      area.prepend(note);
    }
    if (!ok) area.textContent = selected.review
      ? say("This review could not be read. The recording is still available.", "这份复盘未能读取，仍可播放录音。")
      : say("No review was saved for this conversation.", "这次对话没有保存复盘。");
  }
  function renderStatus() {
    const text = {
      loading: ["Loading history…", "正在读取历史记录…"],
      failed: ["Could not read local history. Click Refresh to try again.", "读取本机历史记录失败，请点击刷新重试。"],
      empty: ["Your saved conversations will appear here.", "保存后的自由对话会出现在这里。"],
      detail: ["Loading conversation…", "正在读取这次对话…"],
      unreadable: ["Could not open this conversation. Click Refresh to try again.", "无法打开这次对话，请点击刷新重试。"],
    }[detailState || listState];
    id("historyStatus").hidden = !text;
    id("historyStatus").textContent = text ? say(...text) : "";
  }
  function renderPickers() {
    const date = id("historyDate"), picker = id("historySession");
    const days = [...new Set(sessions.map(x => dayKey(x.startedAt)))];
    const chosenDay = days.includes(date.value) ? date.value : days[0];
    date.replaceChildren(...days.map(day => new Option(day, day)));
    if (chosenDay) date.value = chosenDay;
    const rows = sessions.filter(x => dayKey(x.startedAt) === chosenDay);
    const keep = picker.value;
    const options = rows.map(x => {
      const time = formatDate(x.startedAt, {hour:"2-digit",minute:"2-digit",second:"2-digit",hour12:false});
      const state = x.status === "partial" ? say(" · Partial", " · 部分录音") : "";
      const reviewed = x.hasReview ? say(" · Reviewed", " · 有复盘") : "";
      return new Option([time, duration(x.durationMs), x.model].filter(Boolean).join(" · ") + state + reviewed, x.id);
    });
    picker.replaceChildren(new Option(say("Select a conversation", "选择一次对话"), ""), ...options);
    picker.value = rows.some(x => x.id === keep) ? keep : "";
    id("historyPicker").hidden = !sessions.length;
  }
  async function choose(archiveId) {
    const ticket = ++detailVersion;
    selected = null;
    detailState = archiveId ? "detail" : "";
    stop(); renderDetail(); renderStatus();
    if (!uid(archiveId)) return;
    try {
      const item = await json(archiveId + "/detail");
      if (ticket !== detailVersion) return;
      if (item.id !== archiveId || !Array.isArray(item.turns) || !Number.isFinite(item.durationMs)) throw new Error("Invalid entry");
      selected = item;
      detailState = "";
    } catch {
      if (ticket !== detailVersion) return;
      detailState = "unreadable";
    }
    renderDetail(); renderStatus();
  }
  async function reload() {
    const ticket = ++listVersion;
    listState = "loading"; renderStatus();
    try {
      const data = await json("list");
      if (ticket !== listVersion) return;
      if (!Array.isArray(data.sessions) || data.sessions.some(x => !x || !uid(x.id) ||
          !Number.isFinite(Date.parse(x.startedAt)) || !Number.isFinite(x.durationMs))) throw new Error("Invalid list");
      sessions = data.sessions
        .sort((a,b) => Date.parse(b.startedAt) - Date.parse(a.startedAt) || a.id.localeCompare(b.id));
      listState = sessions.length ? "" : "empty";
      renderPickers();
      if (id("historySession").value || selected || detailState) await choose(id("historySession").value);
    } catch {
      if (ticket !== listVersion) return;
      listState = "failed";
    }
    renderStatus();
  }
  function render() {
    id("talk-history").hidden = !RecordingDisk.available();
    id("historyTitle").textContent = say("Conversation history", "对话历史");
    id("historyDateLabel").textContent = say("Date", "日期");
    id("historySessionLabel").textContent = say("Conversation", "对话");
    id("historyRefresh").textContent = say("Refresh", "刷新");
    renderPickers(); renderDetail(); renderStatus();
  }
  function attach(archiveId) {
    stop();
    liveId = archiveId; liveInfo = null;
    TalkReview.refresh();
  }
  let liveVersion = 0;
  async function saved(archiveId) {
    if (uid(archiveId) && archiveId === liveId) {
      const ticket = ++liveVersion;
      try {
        const info = await json(archiveId + "/detail");
        if (liveId === archiveId && info.id === archiveId && liveVersion === ticket) {
          liveInfo = info;
          TalkReview.refresh();
        }
      } catch { /* The history Refresh action retries a failed local read. */ }
    }
    if (!id("talkPanel").hidden && RecordingDisk.available()) await reload();
  }
  id("historyRefresh").onclick = () => saved(liveId);
  id("historyDate").onchange = () => { renderPickers(); choose(id("historySession").value); };
  id("historySession").onchange = () => choose(id("historySession").value);
  id("historyPlayFull").onclick = () => {
    if (selected) play(selected.id, {track:"mix"}, id("talk-saved-playback"), id("historyPlayFull").textContent);
  };
  window.addEventListener("workspaceviewchange", e => {
    if (e.detail.view === "talk" && RecordingDisk.available()) reload();
    else stop();
  });
  window.addEventListener("workspacelanguagechange", render);
  window.addEventListener("pagehide", stop);
  render();
  if (!id("talkPanel").hidden && RecordingDisk.available()) reload();
  return {attach, saved, addLiveReplay: (parent, anchor) => addReplay(parent, anchor, liveInfo, id("talk-live-playback"))};
})();
