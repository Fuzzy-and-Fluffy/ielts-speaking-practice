// Each reading has only a receiving audio track; the question travels over the data channel.
const ExaminerAudio = (() => {
  let current = null;

  function fixedLine(text) {
    return {
      instructions: "Speak the supplied English line verbatim to the candidate in a calm, conversational voice. "
        + "Start with its first word and finish with its last. Say only those words.",
      input: [{type: "message", role: "user", content: [{type: "input_text", text}]}]
    };
  }

  function stop() {
    const call = current;
    current = null;
    if (!call) return;
    clearTimeout(call.timer);
    call.abort.abort();
    call.channel?.close();
    call.peer?.close();
    call.player.pause();
    call.player.srcObject = null;
  }

  async function speak({text, voice, apiKey, onState}) {
    stop();
    const call = {abort: new AbortController(), player: new Audio()};
    current = call;
    function finish(state, message) {
      if (current !== call) return;
      stop();
      onState(state, message);
    }
    const connectionError = () => finish("error", t(
      "Could not read the question. Check your connection and press Repeat question.",
      "考官未能读题。请检查网络后点「重听本题」。"));
    function timeout(ms, callback = connectionError) {
      clearTimeout(call.timer);
      call.timer = setTimeout(callback, ms);
    }

    onState("connecting");
    try {
      const peer = call.peer = new RTCPeerConnection();
      peer.addTransceiver("audio", {direction: "recvonly"});
      peer.ontrack = event => {
        if (current !== call) return;
        call.player.srcObject = event.streams[0] || new MediaStream([event.track]);
        call.player.play().catch(() => finish("error", t(
          "Audio could not play. Check your sound output and press Repeat question.",
          "未能播放考官声音。请检查声音输出，再点「重听本题」。")));
      };
      peer.onconnectionstatechange = () => {
        if (["failed", "disconnected", "closed"].includes(peer.connectionState)) connectionError();
      };
      const channel = call.channel = peer.createDataChannel("oai-events");
      channel.onclose = channel.onerror = connectionError;
      channel.onopen = () => {
        if (current !== call) return;
        try {
          channel.send(JSON.stringify({type: "response.create", response: {
            conversation: "none", output_modalities: ["audio"],
            ...fixedLine(text)
          }}));
        } catch { connectionError(); }
      };
      channel.onmessage = event => {
        if (current !== call) return;
        let msg;
        try { msg = JSON.parse(event.data); } catch { return; }
        if (msg.type === "output_audio_buffer.started") {
          timeout(120000);
          onState("speaking");
        } else if (msg.type === "output_audio_buffer.stopped") {
          // The data channel can slightly precede the final playout from the RTP jitter buffer.
          timeout(250, () => finish("done"));
        } else if (msg.type === "error" ||
          (msg.type === "response.done" && msg.response?.status !== "completed")) {
          connectionError();
        }
      };
      timeout(45000);
      const offer = await peer.createOffer();
      if (current !== call) return;
      await peer.setLocalDescription(offer);
      if (current !== call) return;
      const payload = {mode: "examiner", consent: true, voice, sdp: offer.sdp};
      if (apiKey?.trim()) payload.apiKey = apiKey.trim();
      const response = await fetch("/api/voice/session", {
        method: "POST", mode: "same-origin", redirect: "error", cache: "no-store",
        headers: {"Content-Type": "application/json"}, signal: call.abort.signal,
        body: JSON.stringify(payload)
      });
      if (current !== call) return;
      if (!response.ok) {
        if ([400, 401, 403].includes(response.status)) finish("error", t(
          "Check your OpenAI key and voice model access, then press Repeat question.",
          "请检查 OpenAI 密钥和语音模型权限，再点「重听本题」。"));
        else if (response.status === 429) finish("error", t(
          "OpenAI's quota or rate limit was reached. Check your balance, then press Repeat question.",
          "OpenAI 的额度或调用频率已达上限。请检查可用额度，稍后点「重听本题」。"));
        else connectionError();
        return;
      }
      const answer = await response.json();
      if (current !== call) return;
      if (!answer.ok || !answer.sdp) { connectionError(); return; }
      await peer.setRemoteDescription({type: "answer", sdp: answer.sdp});
    } catch { connectionError(); }
  }

  return {speak, stop, fixedLine};
})();
