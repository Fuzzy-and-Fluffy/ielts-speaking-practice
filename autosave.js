// One ordered writer per recording. The recorder retains the original in memory for replay.
const RecordingDisk = (() => {
  const available = () => location.protocol === "http:" &&
    ["localhost", "127.0.0.1"].includes(location.hostname);

  function open(metadata, onChange) {
    if (!available()) return null;
    const id = crypto.randomUUID();
    const base = "/api/recordings/" + id + "/";
    const pending = [];
    let nextChunk = 0, audioMs = 0, markerMs = 0;
    let folder = "", snapshot, writtenSnapshot, final, wavWritten = false;
    let material = {paper:metadata.paper, brief:metadata.brief}, writtenMaterial = material;
    let busy = false, closed = false, complete = false, failed = false, retries = 0, timer;

    async function post(route, type, body) {
      const response = await fetch(base + route, {
        method: "POST", mode: "same-origin", redirect: "error",
        headers: { "Content-Type": type }, body,
        signal: AbortSignal.timeout(route === "wav" ? 90000 : 15000),
      });
      if (!response.ok) throw new Error("Local disk write failed");
      const receipt = await response.json();
      if (receipt.ok !== true) throw new Error("Local disk write was not confirmed");
      return receipt;
    }
    const json = (route, value) => post(route, "application/json", JSON.stringify(value));

    async function drain() {
      if (closed || complete || busy || timer) return;
      busy = true;
      try {
        while (!closed) {
          let progressed = false;
          if (pending.length) {
            const chunk = pending[0];
            await post("chunks/" + nextChunk, "application/octet-stream", chunk.data);
            nextChunk++;
            audioMs = chunk.endMs;
            pending.shift();
            progressed = true;
          }
          if (snapshot && snapshot !== writtenSnapshot) {
            const latest = snapshot, documents = material;
            await json("markers", documents === writtenMaterial ? latest : {...latest, material:documents});
            writtenSnapshot = latest;
            writtenMaterial = documents;
            markerMs = latest.durationMs;
            progressed = true;
          }
          if (progressed) {
            retries = 0; failed = false;
            onChange();
            continue;
          }
          if (final && !complete) {
            if (!wavWritten) {
              await post("wav", "audio/wav", await final.wav());
              wavWritten = true;
            }
            await json("finish", {chunkCount:nextChunk, durationMs:final.endMs, interrupted:final.interrupted});
            complete = true; failed = false;
            document.dispatchEvent(new CustomEvent("ielts-recording-saved", {
              detail: {id, autoReview: !final.interrupted && final.autoReview}
            }));
            onChange();
          }
          break;
        }
      } catch {
        if (!closed) {
          failed = true;
          const delay = Math.min(30000, 1000 * 2 ** Math.min(retries++,5));
          timer = setTimeout(() => { timer = null; drain(); }, delay);
          onChange();
        }
      } finally { busy = false; }
    }
    return {
      async prepare() {
        const result = await json("start", metadata);
        if (!result.folder) throw new Error("Recording folder unavailable");
        folder = result.folder;
        onChange();
      },
      chunk(data, endMs, marks) { pending.push({data, endMs}); snapshot = marks; drain(); },
      markers(marks, paper, brief) {
        if (paper !== undefined && (paper !== material.paper || brief !== material.brief)) material = {paper, brief};
        snapshot = marks;
        drain();
      },
      finish(marks, wav, interrupted, autoReview) { snapshot = marks; final = {endMs:marks.durationMs, wav, interrupted, autoReview}; drain(); },
      retry() { clearTimeout(timer); timer = null; drain(); },
      close() { closed = true; clearTimeout(timer); },
      status() { return {folder, confirmedMs:Math.min(audioMs,markerMs), failed, complete, finalizing:!!final && !complete}; }
    };
  }
  return {available, open};
})();
