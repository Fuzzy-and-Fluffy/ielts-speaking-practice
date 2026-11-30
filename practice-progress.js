// The server keeps desktop history independent of the browser's loopback port.
// The standalone file uses one browser storage entry per question.
const PracticeProgress = (() => {
  const seen = new Set(), unsaved = new Map(), writing = new Set();
  const prefix = "speaking.workbench.practice.v1.";
  const key = (part, text) => part + ":" + QuestionCatalog.textKey(text);
  const preparationStore = prefix.replace(".practice.", ".prepared.") + "items";
  let prepared = new Set(), preparing = false, failedPreparation = null, prepRevision = 0;
  // A seasonal update can replace an earlier library heading with the full cue.
  const earlierCues = new Map();
  for (const card of (typeof BANK !== "undefined" && BANK.cards) || []) {
    if (Array.isArray(card.practiceAliases))
      earlierCues.set(key(2, card.prompt), card.practiceAliases);
  }
  const fileMode = location.protocol === "file:";
  let ready = false, unavailable = false, partial = false, reading = false;

  function changed() { window.dispatchEvent(new Event("practicehistorychange")); }
  async function request(data) {
    const response = await fetch("/api/practice-history", {method:"POST", mode:"same-origin",
      redirect:"error", headers:{"Content-Type":"application/json"}, body:JSON.stringify(data), keepalive:!("prepared" in data)});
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
  function filePreparations() {
    const ids = JSON.parse(localStorage.getItem(preparationStore) || "[]");
    if (!Array.isArray(ids) || !ids.every(id => typeof id === "string")) throw new Error("Invalid preparation history");
    return new Set(ids);
  }
  function editable() { return ready && !unavailable && !preparing && !failedPreparation; }
  async function savePreparation(operation) {
    if (!ready || unavailable || preparing || (failedPreparation && failedPreparation !== operation)) return;
    preparing = true;
    prepRevision++;
    changed();
    const apply = keys => {
      for (const text of operation.texts) {
        const id = key(operation.part, text);
        if (operation.prepared) keys.add(id); else keys.delete(id);
      }
    };
    try {
      if (fileMode) {
        const save = () => {
          const keys = filePreparations();
          apply(keys);
          localStorage.setItem(preparationStore, JSON.stringify([...keys]));
          prepared = keys;
        };
        if (navigator.locks) await navigator.locks.request(preparationStore, save);
        else save();
      } else {
        await request(operation);
        apply(prepared);
      }
      failedPreparation = null;
    } catch {
      failedPreparation = operation;
    } finally {
      preparing = false;
      prepRevision++;
      changed();
    }
  }
  function prepare(part, texts, value) {
    // A renamed cue can have been prepared under its old displayed text.
    const targets = value ? texts : texts.flatMap(text => [text, ...(earlierCues.get(key(part,text)) || [])]);
    return savePreparation({part, texts:[...new Set(targets)], prepared:value});
  }
  async function refresh() {
    if (reading) return;
    reading = true;
    const revision = prepRevision;
    try {
      if (fileMode) {
        for (let i = 0; i < localStorage.length; i++) {
          const name = localStorage.key(i);
          if (name?.startsWith(prefix)) seen.add(name.slice(prefix.length));
        }
        if (!preparing) prepared = filePreparations();
      } else {
        const result = await request({});
        if (!Array.isArray(result.items)) throw new Error("Invalid practice history");
        for (const item of result.items) seen.add(key(item.part, item.text));
        if (result.prepared !== undefined && !Array.isArray(result.prepared)) throw new Error("Invalid preparation history");
        if (!preparing && revision === prepRevision)
          prepared = new Set((result.prepared || []).map(item => key(item.part, item.text)));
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
    if (failedPreparation) void savePreparation(failedPreparation);
  }
  function status(part, text) {
    const id = key(part,text);
    const aliases = earlierCues.get(id);
    if (seen.has(id) || aliases?.some(text => seen.has(key(part,text)))) return "done";
    if (!ready || unavailable) return "unknown";
    return prepared.has(id) || aliases?.some(text => prepared.has(key(part,text))) ? "prepared" : "new";
  }
  function message() {
    if (failedPreparation) return t("The preparation change could not be saved. Retry to save it.", "准备标记未保存，请点击重试。");
    if (unsaved.size) return t("Some practice marks could not be saved. Retry before closing.", "部分练习记录未能保存，请在关闭前重试。");
    if (unavailable) return t("Could not read practice history. Retry to see your progress.", "练习记录读取失败，请重试。");
    if (partial) return t("Some older recordings could not be read. Unmarked questions may have been practised.", "部分旧记录无法读取，未标记的题目可能练过。");
    return "";
  }
  return {mark, prepare, editable, refresh, status, message};
})();
