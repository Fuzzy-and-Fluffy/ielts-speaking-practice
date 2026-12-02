// Grade a saved local interview independently of the paper currently on screen.
if (RecordingDisk.available()) {
  const picker = byId("ai-session"), keyInput = byId("ai-key");
  const consent = byId("ai-consent"), submit = byId("ai-submit"), refresh = byId("ai-refresh");
  const complete = byId("ai-complete"), completeKey = byId("ai-complete-key"), completeSubmit = byId("ai-complete-submit");
  const listStatus = byId("ai-list-status"), status = byId("ai-status"), output = byId("ai-result");
  let sessions = [], listVersion = 0, loading = false, sending = false, refreshAfterSend = false;
  let picked = false, result = null, model = "", resultSaved = true;
  let skippedRecordings = 0;
  const pendingReviews = [];
  let autoSelecting = false;
  window.mockReviewInProgress = () => sending || autoSelecting || pendingReviews.length > 0;
  window.addEventListener("beforeunload", event => {
    if (window.mockReviewInProgress()) {
      event.preventDefault();
      event.returnValue = "";
    }
  });
  const settings = byId("key-settings"), settingInput = byId("key-settings-input");
  const settingStatus = byId("key-settings-state"), testKey = byId("key-settings-test");
  const keyConfirmation = byId("key-test-confirmation");
  const realtimeModel = "gpt-realtime-2.1-mini";
  let keyMessage = null, settingsGeneration = 0;
  const folderInput = byId("recording-folder"), folderAction = byId("recording-folder-apply");
  const folderStatus = byId("recording-folder-state");
  const nativePicker = window.chrome?.webview;
  const micAccess = byId("microphone-access");
  const micNote = byId("microphone-choice-note");
  byId("desktop-microphone").hidden = !nativePicker;
  let folderEditable = false, changingFolder = false, savedFolder = "";
  let storageSupported = false, hasSavedKey = false, changingKey = false;

  function updateControls() {
    const available = Boolean(picker.value);
    byId("ai-fields").hidden = !available || sending || autoSelecting || Boolean(result);
    byId("ai-save").hidden = !result;
    complete.hidden = !available || !result || !resultSaved || Array.isArray(result.interviewReview) || autoSelecting;
    completeKey.hidden = byId("ai-complete-key-label").hidden = hasSavedKey;
    completeKey.disabled = sending;
    completeSubmit.disabled = sending || loading || !(hasSavedKey || completeKey.value.trim());
    if (complete.hidden) {
      complete.open = false;
      completeKey.value = "";
    }
    picker.disabled = !available || loading || sending || autoSelecting;
    refresh.disabled = loading || sending || autoSelecting;
    keyInput.disabled = consent.disabled = sending || Boolean(result);
    submit.disabled = !available || loading || autoSelecting || Boolean(listStatus.dataset.error) || sending || Boolean(result) || !consent.checked || !(hasSavedKey || keyInput.value.trim());
    byId("ai-once").hidden = hasSavedKey;
    byId("key-settings-open").hidden = false;
    byId("ai-key-settings").hidden = byId("desktop-key-settings").hidden = !storageSupported;
    byId("ai-key-settings").textContent = hasSavedKey ? t("Using saved key · Settings", "使用已保存密钥 · 设置") : t("Save a key in Settings", "在设置中保存密钥");
    byId("key-settings-remove").hidden = !hasSavedKey;
    byId("key-settings-remove").disabled = changingKey;
    byId("key-settings-save").disabled = changingKey || !settingInput.value.trim();
    testKey.hidden = !hasSavedKey;
    testKey.disabled = changingKey || !hasSavedKey || Boolean(settingInput.value.trim());
    settingInput.disabled = changingKey;
  }

  let replayContext = null, replayBuffer = null, replayRequest = null, clip = null;
  function stopReplay() {
    if (clip) {
      clip.button.textContent = clip.label;
      clip.message.textContent = "";
      if (clip.source) {
        clip.source.onended = null;
        clip.source.stop();
        clip.source.disconnect();
      }
      clip = null;
    }
  }
  function clearReplay() {
    stopReplay();
    replayRequest?.abort();
    replayRequest = replayBuffer = null;
    if (replayContext) {
      replayContext.close().catch(() => {});
      replayContext = null;
    }
  }
  window.addEventListener("workspaceviewchange", event => { if (event.detail.view !== "mock") clearReplay(); });
  window.addEventListener("pagehide", clearReplay);
  async function replayAnswer(row, button, label, message) {
    const same = clip?.button === button;
    stopReplay();
    if (same) return;
    const current = clip = {button, label, message, source:null};
    message.textContent = t(" Loading recording…", " 正在读取录音…");
    try {
      const ctx = replayContext ??= new AudioContext();
      await ctx.resume();
      if (clip !== current) return;
      if (!replayBuffer) {
        replayRequest = new AbortController();
        replayBuffer = fetch("/api/scoring/recording", {
          method:"POST", mode:"same-origin", redirect:"error", cache:"no-store",
          headers:{"Content-Type":"application/json"}, body:JSON.stringify({sessionId:picker.value}),
          signal:replayRequest.signal
        }).then(async response => {
          if (!response.ok) throw new Error();
          return ctx.decodeAudioData(await response.arrayBuffer());
        });
      }
      const buffer = await replayBuffer;
      if (clip !== current) return;
      const offset = row.startMs / 1000, end = Math.min(buffer.duration, row.endMs / 1000);
      if (end <= offset) throw new Error();
      const source = ctx.createBufferSource();
      source.buffer = buffer;
      source.connect(ctx.destination);
      source.onended = () => {
        if (clip !== current) return;
        source.disconnect();
        clip = null;
        button.textContent = label;
      };
      source.start(0, offset, end - offset);
      current.source = source;
      button.textContent = t("Stop replay", "停止回听");
      message.textContent = "";
    } catch {
      if (clip !== current) return;
      clearReplay();
      message.textContent = t(" Could not play this segment. Check the saved recording and try again.", " 未能播放这段录音。请检查已保存的录音后重试。");
    }
  }

  function clearSelectionState() {
    complete.open = false;
    completeKey.value = "";
    clearReplay();
    consent.checked = false;
    keyInput.value = "";
    result = null;
    resultSaved = true;
    model = "";
    output.replaceChildren();
    status.textContent = "";
  }

  function showOptions(preferredId) {
    picker.replaceChildren();
    const dateFormat = new Intl.DateTimeFormat(lang, {dateStyle:"medium", timeStyle:"medium"});
    for (const session of sessions) {
      const recorded = dateFormat.format(new Date(session.recordedAt));
      const duration = stamp(Math.floor(session.durationMs / 1000));
      let label = recorded + " · " + duration;
      if (session.status === "interrupted") label += t(" · Interrupted", " · 中断录音");
      picker.add(new Option(label, session.id));
    }
    if (sessions.some(session => session.id === preferredId)) picker.value = preferredId;
  }

  function recordingListMessage() {
    if (skippedRecordings) return t(
      "Some recording folders or session files could not be read. Check the folders, then refresh.",
      "部分录音文件夹或场次文件无法读取。请检查保存位置和场次文件，然后刷新。");
    if (sessions.length) return "";
    return t("No saved recording yet. Finish and save a recording, then refresh.",
      "暂无已保存的录音。完成录音并保存后，刷新列表。");
  }

  function translate() {
    const title = t("AI speaking estimate", "AI 口语估分");
    byId("ai-link").textContent = byId("ai-title").textContent = title;
    byId("ai-session-label").textContent = t("Saved recording", "已保存的录音");
    byId("ai-key-label").textContent = t("OpenAI API key", "OpenAI API 密钥");
    byId("ai-key-help").textContent = t("Manage keys", "获取密钥");
    byId("key-settings-title").textContent = byId("key-settings-open").textContent = t("Settings", "设置");
    byId("microphone-access-label").textContent = t("Microphone access for new recordings and calls", "新录音和语音连接的麦克风权限");
    micAccess.options[0].text = t("Ask once at next use", "下次使用时询问一次");
    micAccess.options[1].text = t("Allow during practice", "允许练习时使用");
    micAccess.options[2].text = t("Block", "不允许");
    micNote.textContent = micAccess.value === "deny"
      ? t("Microphone access is blocked. Change it in Settings to practise aloud.", "麦克风权限已关闭，可在设置中允许练习使用。")
      : t("Enabling live listening or recording grants microphone access for future practice. You can change this in Settings.", "开启实时听答或面试录音，即允许工作台在以后的练习中使用麦克风，可在设置中更改。");
    byId("recording-folder-label").textContent = t("Mock interview recording folder", "模考录音保存文件夹");
    folderAction.textContent = nativePicker ? t("Choose folder…", "选择文件夹…") : t("Save folder", "保存位置");
    byId("key-settings-label").textContent = t("OpenAI API key", "OpenAI API 密钥");
    byId("key-settings-save").textContent = hasSavedKey ? t("Replace and test", "更换并验证") : t("Save and test", "保存并验证");
    byId("key-settings-remove").textContent = t("Remove saved key", "删除已保存的密钥");
    testKey.textContent = t("Test saved key", "测试已保存的密钥");
    byId("key-test-message").textContent = t("OpenAI confirmed access to the realtime voice model ", "OpenAI 已确认此密钥可访问实时语音模型 ") + realtimeModel + t(".", "。");
    byId("key-test-close").textContent = t("OK", "确定");
    settingStatus.textContent = keyMessage ? t(...keyMessage) : (hasSavedKey
      ? t("Saved for this Windows account.", "已为当前 Windows 账户保存密钥。")
      : t("No saved key.", "尚未保存密钥。"));
    byId("key-settings-close").textContent = t("Close", "关闭");
    byId("settings-key-help").textContent = t("Manage OpenAI keys", "获取或管理 OpenAI 密钥");
    byId("ai-consent-label").textContent = t(
      "The candidate and examiner agree to send this recording, question timeline and assessment brief to OpenAI and use this account’s API credits.",
      "考生与考官均同意将所选录音、题目标记及评分要求发送给 OpenAI，并使用此账户的 API 额度。");
    refresh.textContent = t("Refresh recordings", "刷新录音列表");
    submit.textContent = t("Send once and assess", "发送一次并估分");
    byId("ai-save").textContent = t("Download assessment", "保存评分结果");
    byId("ai-complete-label").textContent = t("Add a transcript and answer comparisons", "补充本场逐字稿与逐题对照");
    byId("ai-complete-key-label").textContent = t("OpenAI API key for this request", "本次使用的 OpenAI API 密钥");
    completeSubmit.textContent = t("Generate from this recording", "使用本场录音生成");
    showOptions(picker.value);
    if (!loading && !listStatus.dataset.error) listStatus.textContent = recordingListMessage();
    if (sending) status.textContent = t("Assessing the recording… Keep this page open.", "正在评估录音，请保持页面打开。");
    if (result) {
      status.textContent = (result.status === "incomplete" ? t("Assessment incomplete", "本次未能评分") :
        result.status === "partial" ? t("Partial assessment", "部分单项已估分") : t("Assessment complete", "评分完成")) + (model ? " · " + model : "");
      if (!resultSaved) status.textContent += t(". Could not save the review. Download the assessment before closing.", "。未能将复盘写入文件夹，请在关闭前下载评分结果。");
      stopReplay();
      output.replaceChildren(Scorecard.resultPanel(result, lang, replayAnswer));
    }
    updateControls();
  }

  async function request(route, payload) {
    const response = await fetch("/api/scoring/" + route, {
      method:"POST", mode:"same-origin", redirect:"error", cache:"no-store",
      headers:{"Content-Type":"application/json"}, body:JSON.stringify(payload),
      signal:AbortSignal.timeout(["assess", "complete-review"].includes(route) ? 330000 : route === "key-test" ? 25000 : 15000)
    });
    const receipt = await response.json();
    if (!response.ok || receipt.ok !== true) {
      if (typeof receipt.error === "string") throw new Error(receipt.error);
      throw new Error(t("The local service could not complete the request.", "本机服务未能完成请求。"));
    }
    return receipt;
  }

  async function loadSavedReview() {
    const id = picker.value;
    if (!sessions.find(session => session.id === id)?.hasReview) return;
    try {
      const reply = await request("review", {sessionId:id});
      if (picker.value !== id || sending) return;
      result = Scorecard.parse(JSON.stringify(reply.result), true);
      model = reply.model || "";
      translate();
    } catch (error) {
      if (picker.value === id) status.textContent = error.message;
    }
  }
  async function loadSessions(preferNewest = false, targetId = "") {
    if (sending) { refreshAfterSend = true; return; }
    if (autoSelecting && !targetId) return;
    const version = ++listVersion;
    loading = true;
    delete listStatus.dataset.error;
    listStatus.textContent = t("Loading recordings…", "正在读取录音…");
    updateControls();
    try {
      const reply = await request("sessions", {});
      if (version !== listVersion) return;
      const previous = picker.value;
      sessions = reply.sessions;
      skippedRecordings = reply.skipped || 0;
      const keepSelection = !preferNewest || picked || consent.checked || keyInput.value || result;
      showOptions(targetId || (keepSelection ? previous : ""));
      if (previous !== picker.value) { clearSelectionState(); picked = false; }
      listStatus.textContent = recordingListMessage();
      if (!result) await loadSavedReview();
      return !targetId || picker.value === targetId;
    } catch {
      if (version !== listVersion) return;
      listStatus.dataset.error = "true";
      listStatus.textContent = t("Could not read saved recordings. Refresh the list to try again.",
        "未能读取已保存的录音，请刷新列表重试。");
      consent.checked = false;
    } finally {
      if (version === listVersion) { loading = false; updateControls(); }
    }
  }

  function keyTestFailure(reason) {
    switch (reason) {
      case "key-test-rejected":
        return ["Saved key not verified. OpenAI rejected it. Replace the key and try again.", "密钥已保存，验证未通过。OpenAI 拒绝了这个密钥，请更换后重试。"];
      case "key-test-permission":
        return ["Saved key not verified. Check access to the realtime voice model, then test again.", "密钥已保存，验证未通过。请检查实时语音模型的访问权限后重试。"];
      case "key-test-limited":
        return ["Saved key not verified. Check API limits and quota, then test again.", "密钥已保存，验证未通过。请检查 API 限额和配额后重试。"];
      case "key-test-invalid-reply":
        return ["Saved key not verified. OpenAI did not confirm realtime voice access. Test again.", "密钥已保存，OpenAI 未确认实时语音权限。请重新验证。"];
      case "key-test-missing":
        return ["Could not read the saved key. Save it again and retry.", "无法读取已保存的密钥。请重新保存并验证。"];
      default:
        return ["Saved key not verified. Check your connection and test again.", "密钥已保存，尚未验证成功。请检查网络后重试。"];
    }
  }

  async function verifySavedKey(generation) {
    keyMessage = ["Saved. Checking realtime voice access with OpenAI…", "密钥已保存，正在向 OpenAI 验证实时语音权限…"];
    translate();
    try {
      const receipt = await request("key-test", {});
      if (receipt.verified !== true || receipt.model !== realtimeModel) throw new Error("key-test-invalid-reply");
      if (settingsGeneration !== generation || !settings.open) {
        keyMessage = null;
        return;
      }
      keyMessage = ["Saved. Realtime voice access verified.", "密钥已保存，实时语音权限验证通过。"];
      keyConfirmation.showModal();
    } catch (error) {
      keyMessage = settingsGeneration === generation ? keyTestFailure(error.message) : null;
    }
  }

  async function keyAction(route, data) {
    if (changingKey) return;
    const generation = settingsGeneration;
    changingKey = true;
    updateControls();
    try {
      if (route === "key-test") {
        if (hasSavedKey) await verifySavedKey(generation);
        return;
      }
      const receipt = await request(route, data);
      if (typeof receipt.supported !== "boolean" || typeof receipt.saved !== "boolean" ||
          (route === "key-save" && (!receipt.supported || !receipt.saved)) ||
          (route === "key-delete" && (!receipt.supported || receipt.saved))) throw new Error();
      storageSupported = receipt.supported;
      hasSavedKey = storageSupported && receipt.saved;
      keyMessage = null;
      byId("mock-key-field").dataset.saved = String(hasSavedKey);
      if (workspaceView === "mock") render();
      if (route !== "key-status") {
        settingInput.value = "";
        keyInput.value = "";
        consent.checked = false;
      }
      if (route === "key-save") await verifySavedKey(generation);
    } catch {
      keyMessage = route === "key-save"
        ? ["Could not confirm the key was saved. Reopen Settings and try again.", "未能确认密钥已保存。请重新打开设置并重试。"]
        : ["Could not read the key settings. Reopen Settings and try again.", "无法读取密钥设置。请重新打开设置并重试。"];
    } finally {
      changingKey = false;
      translate();
    }
  }
  function updateFolderControls() {
    folderInput.readOnly = Boolean(nativePicker) || !folderEditable || changingFolder;
    folderAction.disabled = changingFolder || !folderEditable ||
      (!nativePicker && (!folderInput.value.trim() || folderInput.value === savedFolder));
  }

  async function folderRequest(path) {
    changingFolder = true;
    folderStatus.hidden = true;
    updateFolderControls();
    try {
      const changing = typeof path === "string";
      const reply = await request(changing ? "folder-save" : "folder-status", changing ? {path} : {});
      folderInput.value = savedFolder = reply.path;
      folderEditable = reply.editable;
      if (changing) {
        folderStatus.textContent = t("Saved for future interviews.", "新模考将保存到此文件夹。");
        folderStatus.hidden = false;
      }
    } catch (error) {
      folderStatus.textContent = error.message;
      folderStatus.hidden = false;
    } finally {
      changingFolder = false;
      updateFolderControls();
    }
  }
  folderAction.addEventListener("click", () => {
    if (nativePicker) nativePicker.postMessage("choose-recording-folder");
    else folderRequest(folderInput.value.trim());
  });
  nativePicker?.addEventListener("message", event => {
    if (typeof event.data === "string" && /^microphone=(ask|allow|deny)$/.test(event.data)) {
      micAccess.value = event.data.slice("microphone=".length);
      micAccess.disabled = false;
      micNote.hidden = micAccess.value === "allow";
      translate();
      return;
    }
    const prefix = "recording-folder=";
    if (settings.open && folderEditable && !changingFolder &&
        typeof event.data === "string" && event.data.startsWith(prefix)) {
      folderRequest(event.data.slice(prefix.length));
    }
  });
  folderInput.addEventListener("input", updateFolderControls);
  folderInput.addEventListener("keydown", event => {
    if (event.key === "Enter") { event.preventDefault(); if (!folderAction.disabled) folderAction.click(); }
  });
  function openSettings() {
    settingsGeneration++;
    settingInput.value = "";
    if (nativePicker) { micAccess.disabled = true; nativePicker.postMessage("microphone-status"); }
    settings.showModal();
    folderRequest();
    keyAction("key-status", {});
  }
  byId("key-settings-open").addEventListener("click", openSettings);
  micAccess.addEventListener("change", () => nativePicker?.postMessage("microphone=" + micAccess.value));
  document.addEventListener("change", event => {
    if (nativePicker && event.isTrusted && !micNote.hidden && micAccess.value === "ask" &&
        ["examiner-live-toggle", "mock-record-toggle"].includes(event.target.id) && event.target.checked)
      nativePicker.postMessage("microphone-allow-if-unset");
  }, true);
  nativePicker?.postMessage("microphone-status");
  byId("ai-key-settings").addEventListener("click", openSettings);
  byId("key-settings-close").addEventListener("click", () => settings.close());
  settings.addEventListener("close", () => { settingInput.value = ""; });
  testKey.addEventListener("click", () => {
    if (!testKey.disabled) keyAction("key-test", {});
  });
  settingInput.addEventListener("input", updateControls);
  settings.querySelector("form").addEventListener("submit", event => {
    event.preventDefault();
    if (!changingKey && settingInput.value.trim()) keyAction("key-save", {apiKey:settingInput.value.trim()});
  });
  byId("key-settings-remove").addEventListener("click", () => {
    if (!changingKey && confirm(t("Remove the saved key from this Windows account?", "要从当前 Windows 账户删除已保存的密钥吗？"))) {
      keyAction("key-delete", {confirmed:true});
    }
  });

  async function assessSession(id, key, completeReview = false) {
    if (sending || picker.value !== id) return;
    if (completeReview) {
      if (!result || !resultSaved || Array.isArray(result.interviewReview)) return;
      const recording = picker.selectedOptions[0].textContent;
      if (!confirm(t("Send the selected recording to OpenAI to generate a transcript and answer comparisons? This uses your API credits. ",
                     "将以下录音发送给 OpenAI，生成逐字稿和逐题对照？本次请求将使用你的 API 额度。") + recording)) return;
    } else if (!consent.checked) return;
    const payload = {sessionId:id, consent:true};
    completeKey.value = "";
    if (key) payload.apiKey = key;
    sending = true;
    consent.checked = false;
    keyInput.value = "";
    updateControls();
    status.textContent = t("Assessing the recording… Keep this page open.", "正在评估录音，请保持页面打开。");
    try {
      const reply = await request(completeReview ? "complete-review" : "assess", payload);
      result = Scorecard.parse(JSON.stringify(reply.result), true);
      model = typeof reply.model === "string" ? reply.model : "";
      resultSaved = reply.saved !== false;
      translate();
    } catch (error) {
      const uncertain = t("Check API usage before deciding whether to send again.", "再次送评前，请先核对 API 用量。");
      const reason = error.message === "invalid" || error.message === "transcriptError"
        ? t("The service returned an incomplete assessment.", "服务返回的评分格式不完整。")
        : error.message;
      status.textContent = [reason, uncertain].filter(Boolean).join(" ");
    } finally {
      sending = false;
      updateControls();
      if (refreshAfterSend) { refreshAfterSend = false; loadSessions(); }
      processPendingReviews();
    }
  }
  completeKey.addEventListener("input", updateControls);
  completeSubmit.addEventListener("click", () => {
    if (!complete.hidden && !completeSubmit.disabled) assessSession(picker.value, hasSavedKey ? "" : completeKey.value.trim(), true);
  });
  submit.addEventListener("click", () => {
    if (!submit.disabled) assessSession(picker.value, hasSavedKey ? "" : keyInput.value.trim());
  });

  async function processPendingReviews() {
    if (!pendingReviews.length || sending || autoSelecting) return;
    autoSelecting = true;
    const next = pendingReviews.shift();
    try {
      await initialKeyStatus;
      if (!await loadSessions(false, next.id)) {
        status.textContent = t("Recording saved. Refresh the list and choose this interview to assess it.",
          "本场录音已保存。请刷新列表并选中本场录音继续评分。");
        return;
      }
      if (result) return;
      consent.checked = true;
      if (hasSavedKey || next.key) await assessSession(next.id, hasSavedKey ? "" : next.key);
      else status.textContent = t("Recording saved. Enter an OpenAI key and select Send once and assess.",
        "本场录音已保存。请输入 OpenAI 密钥，然后点「发送一次并估分」。");
    } finally {
      autoSelecting = false;
      updateControls();
      processPendingReviews();
    }
  }
  picker.addEventListener("change", () => { picked = true; clearSelectionState(); updateControls(); loadSavedReview(); });
  byId("ai-save").addEventListener("click", () => {
    if (!result) return;
    const recording = sessions.find(session => session.id === picker.value);
    const timestamp = new Date(recording.recordedAt).toISOString().replace(/[:.]/g, "-");
    Scorecard.downloadText(JSON.stringify(result, null, 2), "ielts-assessment-" + timestamp + ".json", "application/json");
  });
  keyInput.addEventListener("input", updateControls);
  consent.addEventListener("change", updateControls);
  refresh.addEventListener("click", () => loadSessions());
  document.addEventListener("ielts-recording-saved", event => {
    const key = byId("mock-once-key");
    if (event.detail?.autoReview) {
      pendingReviews.push({id:event.detail.id, key:key.value.trim()});
      processPendingReviews();
      if (workspaceView === "mock") byId("ai-title").scrollIntoView({block:"start"});
    } else loadSessions(true);
    key.value = "";
  });
  byId("language").addEventListener("change", translate);
  byId("ai-link").hidden = byId("ai-assessment").hidden = false;
  translate();
  const initialKeyStatus = keyAction("key-status", {});
  loadSessions();
}
