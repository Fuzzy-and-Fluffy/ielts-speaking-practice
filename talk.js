// Audio travels on a peer connection only after Start. Ending the call releases the mic.
const Talk = (() => {
  const panel = byId("talkPanel"), studio = panel.querySelector(".talkStudio");
  const player = byId("talk-output"), key = byId("talk-key");
  const voice = byId("talk-voice");
  const model = byId("talk-model");
  const preferred = setting("talkModel", "");
  if (Array.from(model.options).some(option => option.value === preferred)) model.value = preferred;
  model.onchange = () => { saveSetting("talkModel", model.value); refresh(); };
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
    live: ["Connected. You can both speak at the same time.", "已连接。你和 AI 可以同时说话。"],
    closing: ["Ending the conversation…", "正在结束对话…"],
    closeUnknown: ["Disconnected. OpenAI did not confirm the session end or its final usage.", "连接已断开。OpenAI 未确认会话结束和最终用量。"],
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
      (s?.muted && ["listening", "live"].includes(phase) ? "muted" : phase);
    studio.dataset.state = shown;
    byId("talk-title").textContent = t("English conversation", "英语自由对话");
    byId("talk-voice-label").textContent = t("AI voice", "AI 音色");
    byId("talk-model-label").textContent = t("Conversation model", "对话模型");
    model.disabled = Boolean(s);
    voice.disabled = Boolean(s);
    renderPreview();
    byId("talk-status").textContent = t(...messages[shown]);
    byId("talk-notice").textContent = t(
      "Starting sends your microphone audio to OpenAI and uses API credits. Both voices are recorded on this computer. You can interrupt the reply.",
      "开始后，你的声音会实时发送给 OpenAI 并使用 API 额度。双方声音会录在本机。你可以随时打断回复。");
    byId("talk-review-note").textContent = s?.live ? t(
      "End & review sends your saved microphone recording to OpenAI GPT-Audio-1.5 for a separate API charge.",
      "“结束并复盘”会将本机保存的本人麦克风录音发送给 OpenAI 的 gpt-audio-1.5，另行产生 API 费用。") : t(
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
    review.disabled = phase === "reviewing" || !(s?.live ? s.heardLearner : TalkReview.hasUserTurn());
    byId("talk-end").textContent = phase === "reviewing" ? t("Cancel review", "取消复盘") : t("End conversation", "结束对话");
    byId("talk-end").hidden = !s || Boolean(s.closing);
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

  function release(reason) {
    const s = session;
    session = null;
    phase = reason;
    if (s) {
      s.lastTurnReady?.();
      s.abort.abort();
      clearTimeout(s.timer);
      if (s.capture && !s.capture.finishing) {
        const review = s.reviewRequested ? TalkReview.snapshot() : null;
        s.capture.withReview = Boolean(review);
        void s.capture.finish(review);
      }
      stopTracks(s.stream);
      s.events?.close();
      s.peer?.close();
      s.reviewKey = "";
    }
    TalkReview.cancel();
    player.pause();
    player.srcObject = null;
    player.controls = player.muted = false;
    key.value = "";
    refresh();
  }

  function end(reason = "ended") {
    const s = session;
    if (s?.closing) {
      s.cancelReview = true;
      s.abort.abort();
      return;
    }
    if (s?.live && s.liveStarted && s.events?.readyState === "open") {
      void endLive(s, false, reason);
    } else {
      release(s?.live && s.sessionId && reason === "ended" ? "closeUnknown" : reason);
    }
  }

  async function endLive(s, review, reason = "ended") {
    s.closing = true;
    s.ready = false;
    s.playbackBlocked = false;
    phase = review ? "reviewing" : "closing";
    player.muted = true;
    stopTracks(s.stream);
    refresh();
    const acknowledged = new Promise(resolve => {
      const timeout = setTimeout(() => resolve(false), 3500);
      s.closed = confirmed => { clearTimeout(timeout); resolve(confirmed); };
      try { s.events.send(JSON.stringify({type:"session.close", event_id:crypto.randomUUID()})); }
      catch { s.closed(false); }
    });
    const writing = s.capture.finish(null);
    const confirmed = await acknowledged;
    s.events.close();
    s.peer.close();
    try {
      if (review && !s.cancelReview) {
        await writing;
        if (!await s.capture.waitSaved()) throw new Error("Recording could not be saved");
        if (s.cancelReview) return;
        const body = {consent:true, language:document.documentElement.lang.startsWith("zh") ? "zh" : "en"};
        if (s.reviewKey) body.apiKey = s.reviewKey;
        s.reviewKey = "";
        const response = await fetch("/api/talk-history/" + s.capture.id + "/assess", {
          method:"POST", mode:"same-origin", redirect:"error", cache:"no-store",
          headers:{"Content-Type":"application/json"}, body:JSON.stringify(body), signal:s.abort.signal
        });
        const data = await response.json();
        if (!response.ok || data.ok !== true) throw new Error("Review failed");
        if (!s.cancelReview) {
          TalkReview.showArchived(data.review);
          if (TalkReview.snapshot()) { lastSave = "reviewed"; TalkHistory.saved(s.capture.id); }
        }
      }
    } catch {
      if (!s.cancelReview) TalkReview.showArchived(null);
    } finally {
      if (session === s) release(confirmed ? reason : "closeUnknown");
    }
  }

  function liveEvent(s, message) {
    if (message.type === "session.closed" && message.session?.id === s.sessionId) {
      if (s.closing) s.closed(true);
      else release("ended");
      return;
    }
    if (message.type === "error") {
      if (s.closing) s.closed(false);
      else end(/quota|rate_limit/.test(message.error?.code || "") ? "quota" : "network");
      return;
    }
    if (s.closing) return;
    if (message.type === "session.started" && message.session?.id === s.sessionId && !s.liveStarted) {
      clearTimeout(s.timer);
      s.liveStarted = s.ready = true;
      phase = "live";
    } else if (s.liveStarted && message.type === "session.input_transcript.delta" &&
        typeof message.delta === "string" && message.delta.trim()) {
      s.heardLearner = true;
    }
    refresh();
  }

  function onEvent(s, data) {
    if (session !== s) return;
    let message;
    try { message = JSON.parse(data); } catch { return; }
    if (!message || typeof message.type !== "string") return;
    if (s.live) { liveEvent(s, message); return; }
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
    const s = {abort:new AbortController(), ready:false, muted:false, playbackBlocked:false,
      voice:voice.value, model:model.value, live:model.value === "gpt-live-1.1"};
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
        if (session !== s || !["failed", "disconnected", "closed"].includes(peer.connectionState)) return;
        if (s.closing) s.closed(false); else end("network");
      };
      const channel = s.events = peer.createDataChannel("oai-events");
      channel.onopen = () => {
        if (session !== s || s.live || s.ready) return;
        clearTimeout(s.timer);
        s.ready = true;
        phase = "listening";
        try {
          // Use the session's greeting and conversation instructions for the first turn, too.
          channel.send(JSON.stringify({type:"response.create", response:{output_modalities:["audio"]}}));
        } catch { end("network"); return; }
        refresh();
      };
      channel.onmessage = event => onEvent(s, event.data);
      channel.onerror = channel.onclose = () => {
        if (session !== s) return;
        if (s.closing) s.closed(false); else end("network");
      };
      const offer = await peer.createOffer();
      if (session !== s) return;
      await peer.setLocalDescription(offer);
      if (session !== s) return;
      if (s.live && peer.iceGatheringState !== "complete") await new Promise(resolve => {
        const finish = () => {
          peer.removeEventListener("icegatheringstatechange", check);
          s.abort.signal.removeEventListener("abort", finish);
          resolve();
        };
        const check = () => { if (peer.iceGatheringState === "complete") finish(); };
        peer.addEventListener("icegatheringstatechange", check);
        s.abort.signal.addEventListener("abort", finish, {once:true});
        check();
      });
      if (session !== s) return;
      const payload = {mode:"conversation", consent:true, sdp:peer.localDescription.sdp, voice:s.voice, model:s.model};
      if (keyMode === "once") {
        payload.apiKey = key.value.trim();
        if (s.live) s.reviewKey = payload.apiKey;
      }
      key.value = "";
      const response = await fetch("/api/voice/session", {method:"POST", mode:"same-origin",
        redirect:"error", cache:"no-store", headers:{"Content-Type":"application/json"},
        body:JSON.stringify(payload), signal:s.abort.signal});
      if (session !== s) return;
      const answer = await response.json();
      if (session !== s) return;
      if (!response.ok || answer.ok !== true || !answer.sdp || answer.model !== s.model ||
          (s.live && (typeof answer.sessionId !== "string" || !answer.sessionId))) {
        const status = response.status;
        end(status === 429 ? "quota" : [401,403].includes(status) ? "keyError" : "network");
        return;
      }
      s.sessionId = answer.sessionId;
      const capture = s.capture = new TalkCapture(archiveChanged);
      capture.indexLive = s.live;
      archives.add(capture);
      capture.opening = capture.open(stream, s.model);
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
    if (!s?.ready || phase === "reviewing") return;
    if (s.live) {
      if (!s.heardLearner || !window.confirm(t(
        "End this conversation and send your saved microphone recording to OpenAI GPT-Audio-1.5 for a speaking review? A separate API charge applies.",
        "结束对话并将本机保存的本人麦克风录音发送给 OpenAI 的 gpt-audio-1.5 估分？这会另行产生 API 费用。"))) return;
      await endLive(s, true);
      return;
    }
    if (!TalkReview.hasUserTurn()) return;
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
