// The learner selects which text or JSON to send to the local practice service.
const LocalBankImport = (() => {
  const get = id => document.getElementById(id);
  const filesInput = get("bankJsonFiles"), textInput = get("bankTextFile"), lines = get("bankPastedLines");
  const match = get("bankMatch"), apply = get("bankApply"), message = get("bankImportMessage");
  const maxBytes = 4 * 1024 * 1024;
  let busy = false;

  function announce(text) {
    message.hidden = false;
    message.textContent = text;
  }
  function render() {
    get("localBankTitle").textContent = t("Import personal study materials", "导入本机题库");
    get("bankJsonLabel").textContent = t("Question bank JSON files or a complete bank package", "选择题库 JSON 文件或完整材料包（可多选）");
    get("bankPasteLabel").textContent = t("Paste questions you have permission to use, one per line", "粘贴你获准使用的题目，每行一题");
    get("bankTextLabel").textContent = t("Or read questions from a text file", "或从文本文件读取题目");
    match.textContent = t("Match and import questions", "匹配并导入题目");
    apply.textContent = t("Reload question bank", "刷新题库");
    filesInput.disabled = textInput.disabled = match.disabled = busy;
  }
  async function post(route, data) {
    const response = await fetch(route, {method:"POST", mode:"same-origin", redirect:"error",
      headers:{"Content-Type":"application/json"}, body:JSON.stringify(data)});
    const result = await response.json();
    if (!response.ok || !result.ok) {
      if (response.status === 413) throw new Error("size");
      throw new Error(result.error || "network");
    }
    return result;
  }
  async function perform(fn) {
    if (busy) return;
    busy = true;
    render();
    try { await fn(); }
    catch (error) {
      const code = error.message;
      announce(code === "size" ? t("Select materials smaller than 4 MB.", "请选择小于 4 MB 的材料。") :
        code === "bank-storage-unavailable" ? t("Check available disk space and retry.", "请检查本机磁盘空间后重试。") :
        code === "bank-materials-missing" ? t("The bank index is missing. Reinstall this release and retry.", "本版缺少题库索引，请重新安装后重试。") :
        code === "bank-format-invalid" || error instanceof SyntaxError ? t("Check the September–December 2026 JSON filenames and format, then select the files again.", "请检查 2026 年 9–12 月题库 JSON 的文件名和格式后重新选择。") :
        t("The local import failed. Keep the practice service open and retry.", "导入失败。请确认本机练习服务仍在运行，再试一次。"));
    } finally { busy = false; render(); }
  }
  filesInput.onchange = () => perform(async () => {
    const files = [...filesInput.files];
    filesInput.value = "";
    if (!files.length) return;
    if (files.reduce((n, f) => n + f.size, 0) > maxBytes) throw new Error("size");
    const materials = Object.create(null);
    let packet;
    for (const file of files) {
      const content = JSON.parse((await file.text()).replace(/^\uFEFF/, ""));
      if (files.length === 1 && content?.format) packet = content;
      else {
        if (Object.hasOwn(materials, file.name)) throw new Error("bank-format-invalid");
        materials[file.name] = content;
      }
    }
    if (packet && !confirm(t("Use this complete bank and replace your previous local imports? Your recordings and history are kept.",
      "用这个完整题库替换此前导入的题库和粘贴的题目？录音和练习记录会保留。"))) return;
    const result = await post("/api/bank/import", packet || {files:materials});
    announce(t(`Imported bank: ${result.topics} short-answer topics and ${result.cards} long-turn entries.`,
      `导入后的题库有 ${result.topics} 组短答话题、${result.cards} 项长答题。`));
    apply.hidden = false;
  });
  textInput.onchange = () => perform(async () => {
    const file = textInput.files[0];
    textInput.value = "";
    if (!file) return;
    if (file.size > maxBytes) throw new Error("size");
    lines.value = (await file.text()).replace(/^\uFEFF/, "");
  });
  match.onclick = () => perform(async () => {
    if (!lines.value.trim()) { lines.focus(); return; }
    if (new Blob([lines.value]).size > maxBytes) throw new Error("size");
    const r = await post("/api/bank/match", {text:lines.value});
    announce(t(`${r.matched} distinct questions matched, ${r.added} added, ${r.unmatched} unmatched lines.`,
      `匹配到 ${r.matched} 道不同的题目，本次新增 ${r.added} 道；另有 ${r.unmatched} 行未匹配。`));
    if (r.added) apply.hidden = false;
  });
  function reloadBank(showMessage) {
    if (Recorder.microphoneBusy() || Recorder.hasUnsavedAudio() || Talk.closeState() !== "idle" ||
        window.mockReviewInProgress?.()) {
      showMessage(t("Finish saving your practice before reloading.", "请先结束练习并保存录音，再刷新题库。"));
      return;
    }
    if (everStarted && !finished && !confirm(t("Reload and end the current mock?", "刷新题库并结束本场模考？"))) return;
    location.reload();
  }
  apply.onclick = () => reloadBank(announce);
  return {render, reloadBank};
})();
