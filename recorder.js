/* Local recording for one interview. The localhost server saves the audio on this computer. */
const Recorder = (() => {
  const copy = {
    zh: {
      archiveError: "未能创建录音文件夹。请检查保存位置和可用磁盘空间，再次开始面试。",
      start: "开始录音", stop: "结束录音", ready: "经考生同意后可开始录音。录音和题目标记会持续存入这台电脑。",
      fileReady: "直接打开文件时，录音暂存在本标签页。双击「启动口语模考」可使用自动保存。",
      pending: "请在浏览器中允许使用麦克风。", cancel: "取消", recording: "正在录音 · 换题会自动标记。",
      saving: "正在整理本场录音…", saved: "录音已就绪，可逐题回听。",
      manual: "文件模式下请在关闭页面前下载录音、题目标记及评分说明。按 Ctrl+J 查看已下载文件。",
      creating: "正在创建本场录音文件夹…", writing: "已写入电脑", completing: "正在保存整场文件，请保持页面打开。",
      diskDone: "录音及配套文件已保存到电脑", diskPartial: "已保存中断前的录音及配套文件", location: "保存位置", diskError: "自动保存暂时失败，正在重试。请保持页面打开；结束后也可手动下载。",
      lastWrite: "最近已确认", retryDisk: "立即重试保存",
      empty: "本场没有录音。", denied: "麦克风权限未开启。请在浏览器中允许麦克风后重试。",
      missing: "找不到麦克风。请连接麦克风后重试。", failed: "无法开始录音。请检查麦克风是否可用，然后重试。",
      unsupported: "此浏览器无法录音。请用 Windows 版 Edge 或 Chrome 打开本地文件，或用系统录音机录整场。",
      interrupted: "录音意外中断。", noData: "没有收到录音数据。请检查麦克风后重试。",
      download: "下载录音", index: "下载题目标记", select: "选择题目回听", play: "播放这一段", halt: "停止回听",
      decoding: "正在准备回听…", decodeFailed: "无法单独播放这一段。请使用整场播放器，或下载录音对照题目标记回听。",
      full: "整场录音", first: "开场", partial: "已保留中断前的录音。", tryAgain: "重新录音",
      wav: "下载 WAV（供 AI 评估）", wavBusy: "正在转换 WAV…",
      wavFail: "WAV 转换失败。整场录音仍可下载，请稍后重试。"
    },
    en: {
      archiveError: "The recording folder could not be created. Check the save location and available space, then start the interview again.",
      start: "Start recording", stop: "Stop recording", ready: "With the candidate’s consent, record and save the audio and question markers to this computer as you go.",
      fileReady: "Opening the HTML file keeps audio in this tab. Use the local server launcher to save automatically.",
      pending: "Allow microphone access in your browser.", cancel: "Cancel", recording: "Recording in this tab. Questions are marked as you go.",
      saving: "Preparing your recording…", saved: "Recording ready for replay.",
      manual: "Download the recording, markers and assessment brief before closing this file. Press Ctrl+J to locate your downloads.",
      creating: "Creating the recording folder…", writing: "Saved to computer", completing: "Saving the full set of files. Keep this tab open.",
      diskDone: "Recording and interview files saved", diskPartial: "Partial recording saved with interview files", location: "Folder", diskError: "Automatic save failed. Retrying. Keep this tab open; manual downloads are also available after recording.",
      lastWrite: "Last confirmed", retryDisk: "Retry save now",
      empty: "No audio was recorded.", denied: "Microphone access is off. Allow it in your browser, then try again.",
      missing: "No microphone was found. Connect a microphone and try again.", failed: "Recording could not start. Check your microphone and try again.",
      unsupported: "Recording is unavailable here. Open the local file in Edge or Chrome on Windows, or use Windows Sound Recorder.",
      interrupted: "Recording was interrupted.", noData: "No audio was received. Check the microphone and try again.",
      download: "Download audio", index: "Download question markers", select: "Choose a question to replay", play: "Play this segment", halt: "Stop replay",
      decoding: "Preparing replay…", decodeFailed: "This segment could not be played separately. Use the full player or download the audio and question markers.",
      full: "Full recording", first: "Introduction", partial: "Audio captured before the interruption was retained.", tryAgain: "Retry recording",
      wav: "Download WAV for AI", wavBusy: "Converting to WAV…",
      wavFail: "WAV conversion failed. The original recording is still available. Try again."
    }
  };
  let host, lang = "en", ended = false, state = "idle", issue = "";
  let activeKey = "", activeLabel = "", generation = 0;
  let media, stream, chunks = [], started = 0, duration = 0, markers = [];
  let blob, url, capturedAt, player, context, decoded, decoding, source;
  let clipRun = 0, choice = 0, reviewStatus = "", playButton, statusLine;
  let wavBusy = false, wavFailed = false, wavButton, wavMessage;
  let disk, diskLine, folderLine, retryDiskButton, wavPromise, paper = "", brief = "";
  const t = key => copy[lang][key];
  const elapsed = () => Math.max(0, Math.round(performance.now() - started));
  let answerWindows = [];
  function candidateWindow(start, end) {
    if (state !== "recording" || start < started) return;
    const startMs = Math.ceil(start - started), endMs = Math.floor(end - started);
    if (endMs <= startMs) return;
    const previous = answerWindows.at(-1);
    if (previous?.startMs === startMs) previous.endMs = endMs;
    else if (!previous || previous.endMs <= startMs) answerWindows.push({startMs, endMs});
  }
  const supported = () => !!(window.isSecureContext && navigator.mediaDevices?.getUserMedia && window.MediaRecorder);
  const release = s => s?.getTracks().forEach(track => track.stop());
  const hasUnsavedAudio = () => ["pending", "recording", "saving", "saved"].includes(state) && !disk?.status().complete;
  const liveSeconds = () => state === "recording" && media?.state === "recording"
    ? Math.floor((performance.now() - started) / 1000) : null;
  const isFinalizing = () => state === "saving" || (disk?.status().finalizing && !disk.status().failed);
  function time(ms) {
    const sec = Math.max(0, Math.floor(ms / 1000));
    return Math.floor(sec / 60) + ":" + String(sec % 60).padStart(2, "0");
  }
  function mark(key, label) {
    activeLabel = String(label || "");
    if (activeKey === key) return;
    activeKey = key;
    if (state === "recording") {
      const now = elapsed();
      markers.push({key, label:activeLabel, startMs:now});
      disk?.markers(markerIndex(now), paper, brief);
    }
  }
  function stop(interrupted = false) {
    if (state !== "recording") return;
    duration = elapsed();
    issue = interrupted ? "interrupted" : "";
    state = "saving";
    if (media.state !== "inactive") media.stop();
    release(stream);
    draw();
  }
  async function start() {
    if (ended || state !== "idle" || !supported()) return false;
    const token = ++generation;
    state = "pending";
    issue = "";
    draw();
    let acquired;
    try {
      acquired = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (token !== generation || ended) { release(acquired); return; }
      const type = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4"].find(x => MediaRecorder.isTypeSupported(x));
      const recorder = new MediaRecorder(acquired, type ? { mimeType: type } : undefined);
      capturedAt = new Date();
      const writer = RecordingDisk.open({mime:recorder.mimeType, recordedAt:capturedAt.toISOString(), paper, brief}, updateDiskControls);
      if (writer) {
        try { await writer.prepare(); } catch { throw new Error("archive"); }
      }
      if (token !== generation || ended) { writer?.close(); release(acquired); return false; }
      disk = writer;
      stream = acquired;
      media = recorder;
      chunks = [];
      recorder.ondataavailable = event => {
        if (token !== generation || !event.data.size) return;
        chunks.push(event.data);
        const endMs = state === "saving" ? duration : elapsed();
        disk?.chunk(event.data, endMs, markerIndex(endMs));
      };
      recorder.onerror = () => { if (token === generation) stop(true); };
      recorder.onstop = () => {
        if (token !== generation) return;
        if (state !== "saving") { duration = elapsed(); issue = "interrupted"; }
        release(acquired);
        media = stream = null;
        if (chunks.length) {
          blob = new Blob(chunks, { type: recorder.mimeType || chunks[0].type });
          url = URL.createObjectURL(blob);
          state = "saved";
          disk?.finish(markerIndex(duration), getWav, issue === "interrupted", ended);
        } else {
          state = "idle";
          issue = "noData";
          disk?.close(); disk = null;
        }
        chunks = [];
        draw();
      };
      acquired.getAudioTracks().forEach(track => track.addEventListener("ended", () => {
        if (token === generation) stop(true);
      }));
      recorder.start(1000);
      answerWindows = [];
      started = performance.now();
      markers = [{ key: activeKey, label: activeLabel || t("first"), startMs: 0 }];
      state = "recording";
      disk?.markers(markerIndex(0));
      draw();
      return true;
    } catch (err) {
      release(acquired);
      if (token !== generation) return;
      state = "idle";
      media = stream = null;
      disk?.close(); disk = null;
      issue = err.message === "archive" ? "archiveError" :
        ({NotAllowedError:"denied", SecurityError:"denied", NotFoundError:"missing"})[err.name] || "failed";
      draw();
      return false;
    }
  }
  function cancelPending() {
    if (state !== "pending") return;
    generation++;
    state = "idle";
    draw();
  }
  function finish() {
    ended = true;
    if (state === "pending") cancelPending();
    else if (state === "recording") stop();
    else draw();
  }
  function stopClip() {
    clipRun++;
    if (source) {
      source.onended = null;
      source.stop();
      source.disconnect();
      source = null;
    }
    reviewStatus = "";
    updateClipControls();
  }
  function updateClipControls() {
    if (!playButton || !statusLine) return;
    playButton.textContent = source ? t("halt") : t("play");
    playButton.disabled = reviewStatus === "decoding";
    statusLine.textContent = reviewStatus ? t(reviewStatus) : "";
    statusLine.hidden = !reviewStatus;
  }
  // Decoding avoids relying on a seek table, which MediaRecorder WebM files can lack.
  async function playClip() {
    if (source) { stopClip(); return; }
    const token = ++clipRun;
    reviewStatus = "decoding";
    updateClipControls();
    player?.pause();
    try {
      context ??= new AudioContext();
      const ctx = context;
      await ctx.resume();
      if (token !== clipRun) return;
      if (!decoded) {
        decoding ??= blob.arrayBuffer().then(bytes => ctx.decodeAudioData(bytes));
        const buffer = await decoding;
        if (token !== clipRun) return;
        decoded = buffer;
      }
      const offset = markers[choice].startMs / 1000;
      const end = Math.min((markers[choice+1]?.startMs ?? duration) / 1000, decoded.duration);
      if (end <= offset) throw new Error("Empty segment");
      const segment = ctx.createBufferSource();
      segment.buffer = decoded;
      segment.connect(ctx.destination);
      segment.onended = () => {
        if (token !== clipRun) return;
        segment.disconnect();
        source = null;
        reviewStatus = "";
        updateClipControls();
      };
      segment.start(0, offset, end - offset);
      source = segment;
      reviewStatus = "";
    } catch {
      if (token !== clipRun) return;
      decoding = null;
      reviewStatus = "decodeFailed";
    }
    updateClipControls();
  }
  function save(urlToSave, name) {
    const a = document.createElement("a");
    a.href = urlToSave;
    a.download = name;
    a.click();
  }
  function filename() { return "ielts-speaking-" + capturedAt.toISOString().replace(/[:.]/g, "-"); }
  function updateWavControls() {
    if (!wavButton || !wavMessage) return;
    wavButton.textContent = t(wavBusy ? "wavBusy" : "wav");
    wavButton.disabled = wavBusy;
    wavMessage.hidden = !wavFailed;
    wavMessage.textContent = wavFailed ? t("wavFail") : "";
  }
  function encodeMonoWav(samples) {
    const dataSize = samples.length * 2;
    const bytes = new ArrayBuffer(44 + dataSize);
    const view = new DataView(bytes);
    function fourCC(at, word) {
      for (let i = 0; i < 4; i++) view.setUint8(at + i, word.charCodeAt(i));
    }
    fourCC(0, "RIFF");
    view.setUint32(4, 36 + dataSize, true);
    fourCC(8, "WAVE");
    fourCC(12, "fmt ");
    view.setUint32(16, 16, true);
    view.setUint16(20, 1, true); // Integer PCM
    view.setUint16(22, 1, true); // Mono
    view.setUint32(24, 16000, true);
    view.setUint32(28, 32000, true);
    view.setUint16(32, 2, true);
    view.setUint16(34, 16, true);
    fourCC(36, "data");
    view.setUint32(40, dataSize, true);
    for (let i = 0; i < samples.length; i++) {
      const value = Math.max(-1, Math.min(1, samples[i]));
      view.setInt16(44 + 2 * i, Math.round(value * (value < 0 ? 32768 : 32767)), true);
    }
    return new Blob([bytes], {type:"audio/wav"});
  }
  async function makeWav(recording) {
    // Decode at the output rate, then mix channels only when necessary.
    const decoder = new OfflineAudioContext(1, 1, 16000);
    let buffer = await decoder.decodeAudioData(await recording.arrayBuffer());
    if (buffer.numberOfChannels !== 1 || buffer.sampleRate !== 16000) {
      const frames = Math.ceil(buffer.duration * 16000);
      const mixer = new OfflineAudioContext(1, frames, 16000);
      const track = mixer.createBufferSource();
      track.buffer = buffer;
      track.connect(mixer.destination);
      track.start();
      buffer = await mixer.startRendering();
    }
    return encodeMonoWav(buffer.getChannelData(0));
  }
  function getWav() {
    if (!wavPromise) {
      const current = makeWav(blob);
      wavPromise = current;
      current.catch(() => { if (current === wavPromise) wavPromise = null; });
    }
    return wavPromise;
  }
  async function exportWav() {
    if (!blob || wavBusy) return;
    const token = generation;
    wavBusy = true;
    wavFailed = false;
    updateWavControls();
    try {
      const wav = await getWav();
      if (token !== generation) return;
      const output = URL.createObjectURL(wav);
      save(output, filename() + ".wav");
      setTimeout(() => URL.revokeObjectURL(output), 5000);
    } catch {
      if (token === generation) wavFailed = true;
    } finally {
      if (token === generation) {
        wavBusy = false;
        updateWavControls();
      }
    }
  }
  function markerIndex(endMs) {
    const segments = markers.map((item, i) => ({ ...item, endMs: markers[i+1]?.startMs ?? endMs }));
    const index = {durationMs:endMs, recordedAt:capturedAt.toISOString(), segments};
    if (answerWindows.length) index.answerWindows = answerWindows.filter(w => w.endMs <= endMs).map(w => ({...w}));
    return index;
  }
  function saveMarkers() {
    const index = markerIndex(duration);
    const data = URL.createObjectURL(new Blob([JSON.stringify(index, null, 2)], {type:"application/json"}));
    save(data, filename() + "-markers.json");
    setTimeout(() => URL.revokeObjectURL(data), 5000);
  }
  function reset() {
    generation++;
    disk?.close();
    disk = wavPromise = null;
    stopClip();
    if (media && media.state !== "inactive") media.stop();
    release(stream);
    player?.pause();
    if (url) URL.revokeObjectURL(url);
    if (context && context.state !== "closed") context.close().catch(() => {});
    media = stream = player = context = decoded = decoding = blob = url = null;
    state = "idle";
    ended = false;
    activeKey = activeLabel = issue = "";
    choice = duration = 0;
    wavBusy = wavFailed = false;
    markers = [];
    chunks = [];
    draw();
  }
  function element(tag, parent, content, cls) {
    const el = document.createElement(tag);
    if (content) el.textContent = content;
    if (cls) el.className = cls;
    parent.append(el);
    return el;
  }
  function button(parent, key, action) {
    const el = element("button", parent, t(key));
    el.type = "button";
    el.addEventListener("click", action);
    return el;
  }
  function updateDiskControls() {
    if (!diskLine) return;
    const status = disk?.status();
    diskLine.hidden = !status;
    folderLine.hidden = !status?.folder;
    retryDiskButton.hidden = !status?.failed;
    if (!status) return;
    const confirmed = time(status.confirmedMs);
    const message = status.failed ? t("diskError") + " " + t("lastWrite") + " " + confirmed + "."
      : status.complete ? t(issue === "interrupted" ? "diskPartial" : "diskDone")
      : status.finalizing ? t("completing")
      : status.folder ? t("writing") + " · " + confirmed : t("creating");
    if (diskLine.textContent !== message) diskLine.textContent = message;
    const folder = status.folder ? t("location") + " · " + status.folder : "";
    if (folderLine.textContent !== folder) folderLine.textContent = folder;
  }
  function draw() {
    if (!host) return;
    host.replaceChildren();
    playButton = statusLine = wavButton = wavMessage = null;
    let textKey = state;
    if (state === "idle") textKey = issue || (ended ? "empty" : (supported() ? "ready" : "unsupported"));
    if (textKey === "ready" && !RecordingDisk.available()) textKey = "fileReady";
    let status = t(textKey);
    if (state === "saved" && issue) status = t(issue) + " " + t("partial") + " " + status;
    if (state === "saved" && !disk) status += " " + t("manual");
    const info = element("p", host, status, "recorder-status");
    info.setAttribute("role", "status");
    const actions = element("div", host, "", "recorder-actions");
    diskLine = element("p", host, "", "disk-status");
    folderLine = element("p", host, "", "recording-folder");
    folderLine.style.overflowWrap = "anywhere";
    retryDiskButton = button(actions, "retryDisk", () => disk?.retry());
    updateDiskControls();
    if (state !== "saved") return;
    const ext = blob.type.includes("mp4") ? "m4a" : blob.type.includes("ogg") ? "ogg" : "webm";
    button(actions, "download", () => save(url, filename() + "." + ext));
    wavButton = button(actions, "wav", exportWav);
    button(actions, "index", saveMarkers);
    wavMessage = element("p", host);
    wavMessage.setAttribute("role", "status");
    updateWavControls();
    const area = element("div", host, "", "recorder-review");
    const field = element("label", area, t("select"));
    const select = element("select", field);
    markers.forEach((m, i) => {
      const end = markers[i+1]?.startMs ?? duration;
      const opt = element("option", select, time(m.startMs) + " – " + time(end) + " · " + m.label);
      opt.value = i;
    });
    select.value = choice;
    select.addEventListener("change", () => { stopClip(); choice = Number(select.value); });
    playButton = button(area, "play", playClip);
    statusLine = element("p", area);
    statusLine.setAttribute("role", "status");
    updateClipControls();
    element("p", area, t("full"));
    if (!player) {
      player = document.createElement("audio");
      player.controls = true;
      player.src = url;
      player.addEventListener("play", stopClip);
    }
    player.setAttribute("aria-label", t("full"));
    area.append(player);
  }
  function render(container, options = {}) {
    const newLang = /^zh/i.test(options.lang || "") ? "zh" : "en";
    const changed = host !== container || lang !== newLang || !container?.firstChild;
    host = container;
    lang = newLang;
    if (options.paper !== undefined) paper = options.paper;
    if (options.brief !== undefined) brief = options.brief;
    if (options.label) activeLabel = options.label;
    if (options.finished && !ended) finish();
    else if (changed) draw();
  }
  window.addEventListener("beforeunload", event => {
    if (state === "recording" || state === "saving" || (state === "saved" && !disk?.status().complete)) {
      event.preventDefault();
      event.returnValue = "";
    }
  });
  const microphoneBusy = () => state === "pending" || state === "recording" || isFinalizing();
  function startMessage() {
    if (!supported()) return t("unsupported");
    if (state === "pending") return t("pending");
    return issue ? t(issue) : "";
  }
  return { render, mark, candidateWindow, start, startMessage, finish, hasUnsavedAudio, liveSeconds, isFinalizing, microphoneBusy, reset };
})();
