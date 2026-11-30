// The server keeps desktop history independent of the browser's loopback port.
// The standalone file uses one browser storage entry per question.
const PracticeProgress = (() => {
  const seen = new Set(), unsaved = new Map(), writing = new Set();
  const prefix = "speaking.workbench.practice.v1.";
  const key = (part, text) => part + ":" + QuestionCatalog.textKey(text);
  // A seasonal update can replace an earlier library heading with the full cue.
  const earlierCues = new Map();
  for (const card of (typeof BANK !== "undefined" && BANK.cards) || []) {
    if (Array.isArray(card.practiceAliases))
      earlierCues.set(key(2, card.prompt), card.practiceAliases.map(text => key(2, text)));
  }
  const fileMode = location.protocol === "file:";
  let ready = false, unavailable = false, partial = false, reading = false;

  function changed() { window.dispatchEvent(new Event("practicehistorychange")); }
  async function request(data) {
    const response = await fetch("/api/practice-history", {method:"POST", mode:"same-origin",
      redirect:"error", headers:{"Content-Type":"application/json"}, body:JSON.stringify(data), keepalive:true});
    if (!response.ok) throw new Error("Practice history unavailable");
    const result = await response.json();
    if (!result.ok) throw new Error("Practice history unavailable");
    return result;
  }
  async function write(id, item) {
    if (writing.has(id)) return;
    writing.add(id);
    try {
      if (fileMode) localStorage.setItem(prefix + id, "1");
      else await request(item);
      unsaved.delete(id);
    } catch {
      unsaved.set(id, item);
    } finally {
      writing.delete(id);
      changed();
    }
  }
  function mark(part, text) {
    const id = key(part, text);
    if (seen.has(id)) return;
    seen.add(id);
    void write(id, {part, text});
  }
  async function refresh() {
    if (reading) return;
    reading = true;
    try {
      if (fileMode) {
        for (let i = 0; i < localStorage.length; i++) {
          const name = localStorage.key(i);
          if (name?.startsWith(prefix)) seen.add(name.slice(prefix.length));
        }
      } else {
        const result = await request({});
        if (!Array.isArray(result.items)) throw new Error("Invalid practice history");
        for (const item of result.items) seen.add(key(item.part, item.text));
        partial = !!result.incomplete;
      }
      ready = true;
      unavailable = false;
    } catch {
      unavailable = true;
    } finally {
      reading = false;
      changed();
    }
    for (const [id, item] of unsaved) void write(id, item);
  }
  function status(part, text) {
    const id = key(part,text);
    if (seen.has(id) || earlierCues.get(id)?.some(alias => seen.has(alias))) return "done";
    return ready && !unavailable ? "new" : "unknown";
  }
  function message() {
    if (unsaved.size) return t("Some practice marks could not be saved. Retry before closing.", "部分练习记录未能保存，请在关闭前重试。");
    if (unavailable) return t("Could not read practice history. Retry to see your progress.", "练习记录读取失败，请重试。");
    if (partial) return t("Some older recordings could not be read. Unmarked questions may have been practised.", "部分旧记录无法读取，未标记的题目可能练过。");
    return "";
  }
  return {mark, refresh, status, message};
})();
