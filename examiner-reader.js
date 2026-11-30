// Read the paper aloud, or take turns on a microphone connection explicitly enabled for this exam.
const ExaminerReader = (() => {
  let epoch = 0, state = "", detail = "", resumeClock = false;
  const enabled = () => byId("examiner-voice-toggle").checked;
  const live = () => byId("examiner-live-toggle").checked;
  let liveSession = false;
  const active = () => state === "connecting" || state === "speaking" || state === "checking";
  const hasKey = () => byId("mock-key-field").dataset.saved === "true" || !!byId("mock-once-key").value.trim();

  function drawVoice(previous) {
    const voices = [...byId("talk-voice").options].map(option => option.value).filter(name => name !== previous);
    return voices[Math.floor(Math.random() * voices.length)];
  }

  function renderControls() {
    const available = RecordingDisk.available() && typeof RTCPeerConnection !== "undefined";
    const control = byId("examiner-voice-toggle");
    control.disabled = !available || finished || startingInterview;
    byId("examiner-voice-label").textContent = t("OpenAI examiner voice", "OpenAI 考官读题");
    const name = paper.examinerVoice;
    byId("examiner-voice-name").textContent = t("This paper · ", "本套考官 · ") + name[0].toUpperCase() + name.slice(1);
    byId("examiner-voice-notice").hidden = live();
    byId("examiner-voice-notice").textContent = available
      ? t("Reading or repeating a question uses API credits. Only the examiner’s text is sent to OpenAI.",
          "读题和重听都会使用 API 额度，只向 OpenAI 发送考官台词。")
      : t("Open the desktop app or localhost to hear the examiner.", "请在桌面版或本机网页中开启考官读题。");
    const repeat = byId("examiner-repeat");
    byId("examiner-live-toggle").disabled = control.disabled || !navigator.mediaDevices?.getUserMedia;
    byId("examiner-live-label").textContent = t("Live listening & follow-ups", "实时听答与追问");
    byId("examiner-live-notice").textContent = t(
      "Your microphone audio goes to OpenAI. The same model checks for repeat requests and picks follow-ups from this paper’s Part 3 questions, using additional API credits. Local recording is optional.",
      "麦克风声音实时发送给 OpenAI。同一个模型会判断你是否想重听，并从本套 Part 3 题目中选取追问，这会额外使用 API 额度。本机录音可单独开启。");
    repeat.textContent = t("Repeat question", "重听本题");
    repeat.hidden = !enabled() || !everStarted || finished || stage === 3;
    repeat.disabled = active() || (live() && interviewPaused);
    const field = byId("examiner-voice-status");
    const states = {
      connecting:t("Connecting to the examiner…", "正在连接语音考官…"),
      speaking:t("The examiner is speaking.", "考官正在读题。"),
      checking:t("Processing your answer…", "正在处理你的回答…"),
      listening:t("Listening for the end of your answer.", "正在听你作答，等你说完再继续。"),
      key:t("Enter an OpenAI key above, or save one in Settings.", "请在上方填写 OpenAI 密钥，或在设置中保存密钥。"),
      error:detail || t("Could not read this question. Press Repeat question to try again.", "本题朗读失败，请点「重听本题」重试。")
    };
    field.textContent = live() && interviewPaused && !finished
      ? t("Paused · resume to reconnect the microphone.", "已暂停，继续面试后才会重新连接麦克风。")
      : live() && stage === 3 && !finished
      ? t("Private preparation · microphone audio is not sent to OpenAI.", "独立准备中，麦克风声音不会发送给 OpenAI。")
      : states[state] || "";
    field.hidden = !enabled() || !field.textContent;
  }

  function stop(resume = false, release = true) {
    epoch++;
    if (liveSession) {
      if (release) { LiveExaminer.stop(); liveSession = false; }
      else LiveExaminer.cancel();
    } else if (active()) ExaminerAudio.stop();
    if (resume && resumeClock) deadline = performance.now() + remaining;
    resumeClock = false;
    state = detail = "";
  }

  function read(spokenRepeat = false) {
    if (live() && interviewPaused) return;
    stop(true, false);
    if (!enabled() || workspaceView !== "mock" || document.hidden || !everStarted || finished || stage === 3) return;
    const lines = examinerLines();
    if (!lines.length) return;
    const text = spokenRepeat ? "Of course. " + lines.at(-1) : lines.join(" ");
    const token = epoch;
    resumeClock = deadline !== null;
    if (resumeClock) { remaining = sectionBalance(); deadline = null; }
    if (!hasKey()) {
      state = "key";
      renderControls(); clockUpdate();
      return;
    }
    state = "connecting";
    renderControls(); clockUpdate();
    const isLive = live();
    liveSession = isLive;
    const transport = isLive ? LiveExaminer : ExaminerAudio;
    const listen = isLive && [0,1,4,6].includes(stage);
    function currentAnswer() {
      return epoch === token && state === "listening" && !finished && !document.hidden &&
        !interviewPaused && workspaceView === "mock" && live();
    }
    const discussion = isLive && stage === 6 && !paper.manual ? discussionQuestions() : [];
    const nextQuestions = discussion.length - q - 1 >= 2 && sectionBalance() > 0 ? discussion.slice(q+1) : undefined;
    transport.speak({text, nextQuestions, voice:paper.examinerVoice, apiKey:byId("mock-once-key").value.trim(), listen,
      part1Pacing: isLive && (stage === 0 || stage === 1),
      onCandidateWindow: isLive && [1,4,6].includes(stage) ? (start, end) => {
        if (epoch === token) Recorder.candidateWindow(start, end);
      } : undefined,
      opening: isLive && stage === 0, longTurn: isLive && stage === 4,
      elapsedLongTurnMs: () => lengths[4] * 1000 - sectionBalance(),
      onRepeat: isLive && [0,1,6].includes(stage) ? () => { if (currentAnswer()) read(true); } : undefined,
      onTurn(index) {
        if (listen && currentAnswer()) liveAnswerComplete(nextQuestions ? index : undefined);
      },
      onState(next, diagnostic) {
        if (epoch !== token) return;
        if ((next === "error" || (next === "checking" && stage !== 4)) && deadline !== null) {
          remaining = sectionBalance();
          deadline = null;
          resumeClock = true;
        }
        // The examiner's audible question counts toward interview/discussion time.
        // The separate Part 2 speaking window starts after the invitation to begin.
        if (next === "done" || (next === "speaking" && [0,1,6].includes(stage))) {
          if (resumeClock) deadline = performance.now() + remaining;
          resumeClock = false;
        }
        state = next === "done" && listen ? "listening" : next;
        if (next === "done") markCurrentPractice();
        detail = typeof diagnostic === "string" ? diagnostic : "";
        renderControls(); clockUpdate();
        if (epoch === token && isLive && next === "done") {
          if (stage === 2 || stage === 5) byId("advance").click();
          else if (stage === 7) finishInterview();
        }
      }
    });
  }

  return {enabled, live, active, hasKey, drawVoice, read, stop, renderControls};
})();
