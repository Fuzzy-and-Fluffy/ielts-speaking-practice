// Audio travels on a peer connection only after Start. Ending the call releases the mic.
const Talk = (() => {
  const panel = byId("talkPanel"), studio = panel.querySelector(".talkStudio");
  const player = byId("talk-output"), key = byId("talk-key");
  const voice = byId("talk-voice");
  const previewButton = byId("talk-preview"), previewError = byId("talk-preview-error");
  let sample = null;
  voice.value = setting("voice", "alloy");
  if (!voice.value) voice.selectedIndex = 0;
  voice.onchange = () => {
    stopPreview();
    saveSetting("voice", voice.value);
  };
  let session = null, phase = "idle", keyMode = "loading", keyRequest = 0;
  const archives = new Set();
  let lastSave = "";
  const messages = {
    idle: ["Ready to talk", "准备开始对话"],
    permission: ["Allow microphone access to connect.", "请允许使用麦克风，以连接对话。"],
    connecting: ["Connecting…", "正在连接…"],
    listening: ["Listening. Speak in English.", "正在听，请用英语说话。"],
    thinking: ["Preparing a reply…", "正在准备回复…"],
    speaking: ["Your partner is speaking", "AI 正在说话"],
    muted: ["Microphone muted", "麦克风已静音"],
    reviewing: ["Preparing your speaking review…", "正在复盘这次对话…"],
    ended: ["Conversation ended", "对话已结束"],
    unsupported: ["Open the desktop app or localhost in a browser with microphone access.", "请在桌面应用或支持麦克风的浏览器中打开本机工作台。"],
    microphone: ["Microphone unavailable. Check the device and microphone permission, then try again.", "麦克风无法使用。请检查设备和麦克风权限后重试。"],
    busy: ["The mock interview is using the microphone. Finish saving that recording, then start here.", "模拟面试正在使用麦克风。请先结束并保存录音，再开始对话。"],
    keyError: ["Check your API key and access to the voice model, then try again.", "请检查 API 密钥和语音模型权限后重试。"],
    quota: ["Check your API balance and rate limit, then try again.", "请检查 API 余额与用量限制后重试。"],
    network: ["Voice connection failed. Check your connection and API key, then start again.", "语音连接失败。请检查网络和 API 密钥，再重新开始。"],
    archiveError: ["Local audio capture stopped. Check available disk space and use Retry if shown.", "本机录音保存中断。请检查磁盘空间，有重试按钮时可重新保存。"],
    timeout: ["Connection timed out. Check your network and start again.", "连接超时。请检查网络后重新开始。"],
    playback: ["Press Play on the audio control to hear your partner.", "请点击下方音频控件的播放按钮，收听 AI 的回复。"]
  };

  function supported() {
    return RecordingDisk.available() && window.RTCPeerConnection && navigator.mediaDevices?.getUserMedia;
  }

  function renderPreview() {
    previewButton.textContent = sample ? t("Stop preview", "停止试听") : t("Preview", "试听");
    previewButton.disabled = Boolean(session);
    byId("talk-voice-note").textContent = t("Sample sound · ", "样音听感 · ") + t(...TALK_VOICE_NOTES[voice.value]);
    if (!previewError.hidden) previewError.textContent = t(
      "Connect to the internet for the first preview, then try again.", "首次试听需要联网，请连接网络后再试。");
  }

  function stopPreview() {
    if (sample) {
      sample.onended = sample.onerror = null;
      sample.pause();
      sample = null;
    }
    previewError.hidden = true;
    renderPreview();
  }

  previewButton.onclick = () => {
    if (sample) { stopPreview(); return; }
    if (session || panel.hidden) return;
    const audio = new Audio((location.protocol === "file:" ? "https://cdn.openai.com/API/voice-previews/" : "/voice-previews/") + encodeURIComponent(voice.value) + ".flac");
    sample = audio;
    previewError.hidden = true;
    renderPreview();
    audio.onended = () => { if (sample === audio) stopPreview(); };
    const failed = () => {
      if (sample !== audio) return;
      stopPreview();
      previewError.hidden = false;
      renderPreview();
    };
    audio.onerror = failed;
    audio.play().catch(failed);
  };

  const archiveMessages = {
    recording: ["Saving the conversation on this computer", "正在本机保存对话录音"],
    saving: ["Finishing the local archive…", "正在完成本机存档…"],
    saved: ["Recording saved on this computer.", "本次录音已保存到本机。"],
    reviewed: ["Recording and review saved on this computer.", "本次录音和复盘已保存到本机。"],
    failed: ["Local save failed. Check disk space, keep this window open, then retry.", "本机保存失败。请检查磁盘空间，保留本窗口后重试。"],
    partial: ["Recording interrupted. History contains the audio written before the interruption.", "录音中断，可在历史记录中查看已写入的部分。"],
    unavailable: ["Local recording could not start. Check disk space and microphone access, then start again.", "本机录音未能开始。请检查磁盘空间和麦克风权限后重新开始。"]
  };

  function archiveStatus() {
    const outstanding = [...archives];
    const failed = outstanding.some(a => a.failed);
    const state = failed ? "failed" : outstanding.some(a => a.finishing) ? "saving" :
      session?.capture?.opened ? "recording" : lastSave;
    const label = byId("talk-archive-status");
    label.hidden = !state;
    label.textContent = state ? t(...archiveMessages[state]) : "";
    const retry = byId("talk-archive-retry");
    retry.hidden = !failed;
    retry.textContent = t("Retry local save", "重新保存到本机");
  }

  function archiveChanged(archive) {
    if (archive.closed && !archive.writing && !archive.queue.length && !archive.failed && archives.delete(archive)) {
      lastSave = archive.saved ? (archive.withReview ? "reviewed" : "saved") :
        (archive.opened ? "partial" : "unavailable");
      if (archive.opened) TalkHistory.saved(archive.id);
    }
    if ((archive.failed || archive.incomplete || archive.slow) && session?.capture === archive && !archive.finishing) {
      end("archiveError");
    }
    archiveStatus();
  }

  function closeState() {
    if (session || [...archives].some(a => a.failed)) return "recording";
    return archives.size ? "saving" : "idle";
  }

  function refresh() {
    const s = session, connected = Boolean(s?.ready);
    const shown = s?.playbackBlocked ? "playback" :
      (s?.muted && phase === "listening" ? "muted" : phase);
    studio.dataset.state = shown;
    byId("talk-title").textContent = t("English conversation", "英语自由对话");
    byId("talk-voice-label").textContent = t("AI voice", "AI 音色");
    voice.disabled = Boolean(s);
    renderPreview();
    byId("talk-status").textContent = t(...messages[shown]);
    byId("talk-notice").textContent = t(
      "Starting sends your microphone audio to OpenAI and uses API credits. Both voices are recorded on this computer. You can interrupt the reply.",
      "开始后，你的声音会实时发送给 OpenAI 并使用 API 额度。双方声音会录在本机。你可以随时打断回复。");
    byId("talk-review-note").textContent = t(
      "End & review uses this conversation’s audio and additional API tokens for practice feedback.",
      "“结束并复盘”会使用本次对话的语音和额外 API 额度，生成练习反馈。");
    byId("talk-review-note").hidden = !connected;
    byId("talk-key-label").textContent = t("OpenAI API key for this call", "仅本次使用的 OpenAI API 密钥");
    byId("talk-settings").textContent = keyMode === "failed" ? t("Retry key lookup", "重新检查密钥") :
      t("Set an API key in Settings", "在设置中填写 API 密钥");
    byId("talk-once").hidden = Boolean(s) || keyMode !== "once";
    byId("talk-settings").hidden = Boolean(s) || !["settings", "failed"].includes(keyMode);
    const start = byId("talk-start");
    start.textContent = t("Start conversation", "开始对话");
    start.hidden = Boolean(s);
    start.disabled = !supported() || !(keyMode === "saved" || (keyMode === "once" && key.value.trim()));
    const mute = byId("talk-mute");
    mute.textContent = s?.muted ? t("Unmute microphone", "打开麦克风") : t("Mute microphone", "麦克风静音");
    mute.hidden = !connected || phase === "reviewing";
    mute.setAttribute("aria-pressed", String(Boolean(s?.muted)));
    const review = byId("talk-review");
    review.textContent = t("End & review", "结束并复盘");
    review.hidden = !connected;
    review.disabled = phase === "reviewing" || !TalkReview.hasUserTurn();
    byId("talk-end").textContent = phase === "reviewing" ? t("Cancel review", "取消复盘") : t("End conversation", "结束对话");
    byId("talk-end").hidden = !s;
    archiveStatus();
    TalkReview.refresh();
  }

  async function readKey() {
    const version = ++keyRequest;
    if (!supported()) { phase = "unsupported"; refresh(); return; }
    keyMode = "loading";
    refresh();
    try {
      const response = await fetch("/api/scoring/key-status", {method:"POST", mode:"same-origin",
        redirect:"error", cache:"no-store", headers:{"Content-Type":"application/json"},
        body:"{}", signal:AbortSignal.timeout(12000)});
      const receipt = await response.json();
      if (!response.ok || receipt.ok !== true) throw new Error();
      if (keyRequest !== version) return;
      keyMode = receipt.supported ? (receipt.saved ? "saved" : "settings") : "once";
    } catch {
      if (keyRequest !== version) return;
      keyMode = "failed";
      phase = "network";
    }
    refresh();
  }

  function stopTracks(stream) {
    for (const track of stream?.getTracks() || []) track.stop();
  }

  function end(reason = "ended") {
    const s = session;
    session = null;
    phase = reason;
    if (s) {
      s.lastTurnReady?.();
      s.abort.abort();
      clearTimeout(s.timer);
      if (s.capture) {
        const review = s.reviewRequested ? TalkReview.snapshot() : null;
        s.capture.withReview = Boolean(review);
        void s.capture.finish(review);
      }
      stopTracks(s.stream);
      s.events?.close();
      s.peer?.close();
    }
    TalkReview.cancel();
    player.pause();
    player.srcObject = null;
    player.controls = player.muted = false;
    key.value = "";
    refresh();
  }

  function onEvent(s, data) {
    if (session !== s) return;
    let message;
    try { message = JSON.parse(data); } catch { return; }
    if (!message || typeof message.type !== "string") return;
    s.capture?.observe(message);
    TalkReview.observe(message);
    if (message.type === "input_audio_buffer.speech_started") s.uncommitted = true;
    if (message.type === "input_audio_buffer.committed") {
      s.uncommitted = false;
      s.lastTurnReady?.();
    }
    if (phase === "reviewing") return;
    switch (message.type) {
      case "input_audio_buffer.speech_started": phase = "listening"; break;
      case "input_audio_buffer.speech_stopped": phase = "thinking"; break;
      case "output_audio_buffer.started": phase = "speaking"; break;
      case "output_audio_buffer.stopped":
      case "output_audio_buffer.cleared": phase = "listening"; break;
      case "response.done":
        if (message.response?.status === "failed") { end("network"); return; }
        if (phase === "thinking") phase = "listening";
        break;
      case "error":
        end(/quota|rate_limit/.test(message.error?.code || "") ? "quota" : "network");
        return;
    }
    refresh();
  }

  async function start() {
    if (session || panel.hidden || byId("talk-start").disabled) return;
    stopPreview();
    if (Recorder.microphoneBusy()) { phase = "busy"; refresh(); return; }
    TalkReview.reset();
    TalkHistory.attach(null);
    lastSave = "";
    const s = {abort:new AbortController(), ready:false, muted:false, playbackBlocked:false, voice:voice.value};
    session = s;
    phase = "permission";
    refresh();
    try {
      const stream = await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:true}, video:false});
      if (session !== s) { stopTracks(stream); return; }
      s.stream = stream;
      phase = "connecting";
      refresh();
      s.timer = setTimeout(() => { if (session === s) end("timeout"); }, 45000);
      const peer = s.peer = new RTCPeerConnection();
      const microphone = stream.getAudioTracks()[0];
      if (!microphone) { end("microphone"); return; }
      microphone.onended = () => { if (session === s && phase !== "reviewing") end("microphone"); };
      peer.addTrack(microphone, stream);
      peer.ontrack = event => {
        if (session !== s || phase === "reviewing") return;
        player.srcObject = event.streams[0] || new MediaStream([event.track]);
        try {
          s.capture.attachPartner(player.srcObject);
        } catch {
          s.capture.incomplete = true;
          end("archiveError");
          return;
        }
        player.play().catch(() => {
          if (session !== s || phase === "reviewing") return;
          s.playbackBlocked = true;
          player.controls = true;
          refresh();
        });
      };
      peer.onconnectionstatechange = () => {
        if (session === s && ["failed", "disconnected", "closed"].includes(peer.connectionState)) end("network");
      };
      const channel = s.events = peer.createDataChannel("oai-events");
      channel.onopen = () => {
        if (session !== s) return;
        clearTimeout(s.timer);
        s.ready = true;
        phase = "listening";
        refresh();
      };
      channel.onmessage = event => onEvent(s, event.data);
      channel.onerror = channel.onclose = () => { if (session === s) end("network"); };
      const offer = await peer.createOffer();
      if (session !== s) return;
      await peer.setLocalDescription(offer);
      if (session !== s) return;
      const payload = {consent:true, sdp:offer.sdp, voice:s.voice};
      if (keyMode === "once") payload.apiKey = key.value.trim();
      key.value = "";
      const response = await fetch("/api/voice/session", {method:"POST", mode:"same-origin",
        redirect:"error", cache:"no-store", headers:{"Content-Type":"application/json"},
        body:JSON.stringify(payload), signal:s.abort.signal});
      if (session !== s) return;
      const answer = await response.json();
      if (session !== s) return;
      if (!response.ok || answer.ok !== true || !answer.sdp) {
        const status = response.status;
        end(status === 429 ? "quota" : [401,403].includes(status) ? "keyError" : "network");
        return;
      }
      const capture = s.capture = new TalkCapture(archiveChanged);
      archives.add(capture);
      capture.opening = capture.open(stream);
      try {
        await capture.opening;
      } catch {
        if (session === s) end("archiveError");
        return;
      }
      if (session !== s) return;
      TalkHistory.attach(capture.id);
      void capture.startMediaClock(peer);
      await peer.setRemoteDescription({type:"answer", sdp:answer.sdp});
    } catch {
      if (session === s) end(phase === "permission" ? "microphone" : "network");
    }
  }

  async function reviewCall() {
    const s = session;
    if (!s?.ready || phase === "reviewing" || !TalkReview.hasUserTurn()) return;
    phase = "reviewing";
    s.reviewRequested = true;
    for (const track of s.stream.getAudioTracks()) track.enabled = false;
    s.playbackBlocked = false;
    player.muted = true;
    player.controls = false;
    refresh();
    try {
      if (s.uncommitted) {
        await new Promise(resolve => {
          const timer = setTimeout(resolve, 1500);
          s.lastTurnReady = () => { clearTimeout(timer); resolve(); };
        });
      }
      if (session !== s) return;
      stopTracks(s.stream);
      await s.capture.freeze();
      if (session !== s) return;
      await TalkReview.request(s.events);
    } finally {
      if (session === s) end();
    }
  }

  byId("talk-start").onclick = start;
  byId("talk-review").onclick = reviewCall;
  byId("talk-end").onclick = () => end();
  byId("talk-archive-retry").onclick = () => {
    for (const archive of archives) if (archive.failed) archive.retry();
    archiveStatus();
  };
  byId("talk-mute").onclick = () => {
    if (!session?.ready || phase === "reviewing") return;
    session.muted = !session.muted;
    for (const track of session.stream.getAudioTracks()) track.enabled = !session.muted;
    refresh();
  };
  byId("talk-settings").onclick = () => {
    if (keyMode === "failed") { phase = "idle"; readKey(); }
    else byId("key-settings-open").click();
  };
  byId("key-settings").addEventListener("close", () => { if (!panel.hidden && !session) readKey(); });
  key.oninput = refresh;
  player.onplaying = () => {
    if (session?.playbackBlocked) { session.playbackBlocked = false; player.controls = false; refresh(); }
  };
  window.addEventListener("workspaceviewchange", event => {
    if (event.detail.view === "talk") readKey();
    else {
      stopPreview();
      keyRequest++;
      key.value = "";
      if (session) end();
    }
  });
  window.addEventListener("pagehide", () => { stopPreview(); end(); });
  window.addEventListener("beforeunload", event => {
    if (closeState() !== "idle") { event.preventDefault(); event.returnValue = ""; }
  });
  window.addEventListener("workspacelanguagechange", refresh);
  if (!panel.hidden) readKey(); else refresh();
  return {refresh, closeState};
})();
