// Dedicated local archive. Channel 1 is the learner; channel 2 is the full mix.
const TalkCapture = (() => {
  const sampleRate = 24000;
  const worklet = `
    class TalkPCM extends AudioWorkletProcessor {
      constructor() {
        super();
        this.pcm = new Int16Array(sampleRate); // Half a second of two-channel audio.
        this.used = 0;
        this.started = false;
        this.stopped = false;
        this.port.onmessage = () => {
          this.stopped = true;
          this.flush();
          this.port.postMessage({stopped:true});
        };
      }
      flush() {
        if (!this.used) return;
        const data = this.pcm.slice(0, this.used).buffer;
        this.port.postMessage({data}, [data]);
        this.used = 0;
      }
      process(inputs, outputs) {
        if (this.stopped) return false;
        if (!this.started) {
          this.port.postMessage({firstFrame:currentFrame});
          this.started = true;
        }
        const mic = inputs[0][0], partner = inputs[1][0];
        for (let i = 0; i < outputs[0][0].length; i++) {
          const voice = mic ? mic[i] : 0;
          const other = partner ? partner[i] : 0;
          this.pcm[this.used++] = Math.round(32767 * Math.max(-1, Math.min(1, voice)));
          this.pcm[this.used++] = Math.round(16383 * Math.max(-2, Math.min(2, voice + other)));
          if (this.used === this.pcm.length) this.flush();
        }
        return true; // The connected output is silent; normal playback remains in the audio element.
      }
    }
    registerProcessor("talk-pcm", TalkPCM);
  `;

  class Archive {
    constructor(change) {
      this.id = crypto.randomUUID();
      this.change = change;
      this.queue = [];
      this.markers = [];
      this.starts = new Map();
      this.energy = [];
      this.mediaEpoch = null;
      this.frames = 0;
      this.pendingBytes = 0;
      this.chunkCount = 0;
      this.firstFrame = null;
      this.saved = false;
      this.failed = false;
      this.incomplete = false;
      this.finishing = false;
      this.writing = false;
    }

    async post(action, body, binary = false) {
      const response = await fetch("/api/talk-history/" + this.id + "/" + action, {
        method:"POST", mode:"same-origin", redirect:"error", cache:"no-store",
        headers:{"Content-Type":binary ? "application/octet-stream" : "application/json"},
        body:binary ? body : JSON.stringify(body), signal:AbortSignal.timeout(18000)
      });
      if (!response.ok || (await response.json()).ok !== true) throw new Error("Local archive write failed");
    }

    enqueue(action, data, binary = false) {
      this.queue.push({action, data, binary});
      if (binary) this.pendingBytes += data.byteLength;
      this.drain();
      // Halt the call while slow storage catches up, instead of keeping unlimited audio in RAM.
      if (this.pendingBytes > sampleRate * 4 * 60 && !this.slow) {
        this.slow = true;
        this.change(this);
      }
    }

    async drain() {
      if (this.writing || this.failed) return;
      this.writing = true;
      try {
        while (this.queue.length) {
          const task = this.queue[0];
          await this.post(task.action, task.data, task.binary);
          this.queue.shift();
          if (task.binary) this.pendingBytes -= task.data.byteLength;
          if (task.action === "finish") this.saved = true;
        }
      } catch {
        // The unacknowledged task remains at the head. Sequence numbers and bodies survive a retry.
        this.failed = true;
      } finally {
        this.writing = false;
        if (this.saved || this.failed) this.onSave?.(this.saved);
        this.change(this);
      }
    }

    retry() {
      this.failed = false;
      this.drain();
    }

    async open(stream, model) {
      const context = this.context = new AudioContext({sampleRate});
      const code = URL.createObjectURL(new Blob([worklet], {type:"application/javascript"}));
      try {
        await context.audioWorklet.addModule(code);
        await context.resume();
        if (this.finishing) return;
        await this.post("start", {startedAt:new Date().toISOString(), sampleRate, model});
        this.opened = true;
        if (this.finishing) return;
        const node = this.node = new AudioWorkletNode(context, "talk-pcm", {
          numberOfInputs:2, numberOfOutputs:1, outputChannelCount:[1],
          channelCount:1, channelCountMode:"explicit"
        });
        node.port.onmessage = ({data}) => {
          if (data.firstFrame !== undefined) this.firstFrame = data.firstFrame;
          if (data.data) {
            this.measureLearner(data.data);
            this.frames += data.data.byteLength / 4;
            this.enqueue("chunks/" + this.chunkCount++, data.data, true);
            this.writeMarkers();
          }
          if (data.stopped) this.flushed?.();
        };
        node.onprocessorerror = () => { this.incomplete = true; this.change(this); };
        context.onstatechange = () => {
          if (!this.finishing && !this.freezing && context.state !== "running") {
            this.incomplete = true;
            this.change(this);
          }
        };
        this.mic = context.createMediaStreamSource(stream);
        this.mic.connect(node, 0, 0);
        node.connect(context.destination);
      } finally {
        URL.revokeObjectURL(code);
      }
    }

    attachPartner(stream) {
      if (!this.node || this.finishing) return;
      this.partner?.disconnect();
      this.partner = this.context.createMediaStreamSource(stream);
      this.partner.connect(this.node, 0, 1);
    }

    position() {
      if (this.firstFrame === null) return 0;
      return Math.max(0, Math.round((this.context.currentTime - this.firstFrame / sampleRate) * 1000));
    }

    measureLearner(buffer) {
      const pcm = new Int16Array(buffer);
      const width = sampleRate / 50; // 20 ms, using just the original microphone channel.
      for (let frame = 0; frame < pcm.length / 2; frame += width) {
        const count = Math.min(width, pcm.length / 2 - frame);
        let squares = 0;
        for (let i = 0; i < count; i++) squares += pcm[(frame + i) * 2] ** 2;
        this.energy.push(squares / count > 10000);
      }
    }

    async startMediaClock(peer) {
      // Called before setRemoteDescription: the peer cannot have sent any audio
      // before this point. Bound the first RTP packet with actual sender stats,
      // independently of when a VAD message happens to reach the UI thread.
      let lastZero = this.context.currentTime;
      try {
        while (!this.finishing && !this.freezing && peer.connectionState !== "closed") {
          const before = this.context.currentTime;
          const stats = await peer.getStats();
          const after = this.context.currentTime;
          if ([...stats.values()].some(x => x.type === "outbound-rtp" &&
              (x.kind || x.mediaType) === "audio" && x.packetsSent > 0)) {
            // If the renderer stalled during transport startup, leave replay
            // unlinked rather than assigning somebody else's words to a note.
            if (after - lastZero <= .25) this.mediaEpoch = (after + lastZero) / 2;
            return;
          }
          lastZero = before;
          await new Promise(resolve => setTimeout(resolve, 25));
        }
      } catch { /* Audio is still archived; an unknown clock cannot produce a replay link. */ }
    }

    observe(event) {
      if (!event.item_id || this.finishing || this.firstFrame === null) return;
      if (event.type === "input_audio_buffer.speech_started" && Number.isFinite(event.audio_start_ms)) {
        this.starts.set(event.item_id, {time:event.audio_start_ms, arrived:this.position()});
      }
      if (event.type !== "input_audio_buffer.speech_stopped") return;
      const start = this.starts.get(event.item_id);
      this.starts.delete(event.item_id);
      if (!start || this.mediaEpoch === null || !Number.isFinite(event.audio_end_ms) ||
          !(event.audio_end_ms > start.time) || start.time < 0) return;
      const originMs = Math.round((this.mediaEpoch - this.firstFrame / sampleRate) * 1000);
      const startMs = Math.max(0, originMs + Math.round(start.time));
      const endMs = originMs + Math.round(event.audio_end_ms);
      const startLag = start.arrived - startMs;
      const endLag = this.position() - endMs;
      // Arrival times only veto an implausible alignment. They never shift the
      // interval. The start notification includes the server's pre-speech padding.
      if (startLag < -250 || endLag < -250 || (startLag > 750 && endLag > 450)) return;
      if (endMs > startMs) {
        this.markers.push({id:event.item_id, startMs, endMs});
        this.writeMarkers();
      }
    }

    writeMarkers(final = false) {
      const duration = Math.floor(this.frames * 1000 / sampleRate);
      const ready = [];
      this.markers = this.markers.filter(marker => {
        if (!final && marker.endMs > duration) return true;
        const endMs = Math.min(marker.endMs, duration);
        const from = Math.ceil(marker.startMs / 20), to = Math.floor(endMs / 20);
        if (marker.endMs - endMs <= 100 && this.energy.slice(from, to).filter(Boolean).length >= 2) {
          ready.push({...marker, endMs});
        }
        return false;
      });
      if (ready.length) this.enqueue("turns", {turns:ready});
    }

    async stopAudio() {
      if (!this.node) return;
      // The worklet flushes any final partial chunk before its stop acknowledgement.
      const flushed = await new Promise(resolve => {
        const timer = setTimeout(() => resolve(false), 2000);
        this.flushed = () => { clearTimeout(timer); resolve(true); };
        this.node.port.postMessage("stop");
      });
      if (!flushed) this.incomplete = true;
      this.node.port.onmessage = null;
      this.mic?.disconnect();
      this.partner?.disconnect();
      this.node.disconnect();
    }

    freeze() {
      if (!this.freezing) this.freezing = this.stopAudio();
      return this.freezing;
    }

    // Live transcript fragments have no provider turn ID. Index voiced regions of the
    // recorded microphone itself, with boundaries on the same clock as learner.wav.
    indexLiveMicrophone() {
      let first = -1, last = -1;
      for (let i = 0; i <= this.energy.length; i++) {
        if (this.energy[i]) {
          if (first < 0) first = i;
          last = i;
        } else if (first >= 0 && (i === this.energy.length || i - last >= 25)) {
          if (last - first >= 4) this.markers.push({id:"mic-" + first, startMs:first * 20, endMs:(last + 1) * 20});
          first = -1;
        }
      }
    }

    waitSaved() {
      if (this.saved || this.failed || this.incomplete || !this.opened) return Promise.resolve(this.saved);
      return new Promise(resolve => { this.onSave = resolve; });
    }

    async finish(review) {
      if (this.finishing) return;
      this.finishing = true;
      try {
        await this.opening;
        await this.freeze();
        if (!this.opened) return;
        if (this.indexLive) this.indexLiveMicrophone();
        this.writeMarkers(true);
        if (review) this.enqueue("review", {review});
        // Keep a readable interrupted archive when the audio processor could not flush.
        if (!this.incomplete) this.enqueue("finish", {chunkCount:this.chunkCount});
      } catch {
        this.incomplete = true;
      } finally {
        if (this.context && this.context.state !== "closed") await this.context.close().catch(() => {});
        this.closed = true;
        this.change(this);
      }
    }
  }
  return Archive;
})();
