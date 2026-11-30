const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const controls = new Map();
const turns = [];
const scenario = {
  stage: 1, q: 0, deadline: 9000, remaining: 9000, paper: {examinerVoice: "ash"},
  interviewPaused: false, workspaceView: "mock", document: {hidden: false}, everStarted: true,
  finished: false, startingInterview: false,
  advances: 0, now: 1000, lengths: [30,240,30,60,120,30,270,0],
  t: en => en, RecordingDisk: {available: () => true}, RTCPeerConnection: class {}, navigator: {mediaDevices: {getUserMedia() {}}},
  byId: id => {
    if (!controls.has(id)) controls.set(id, {dataset: {}, value: "", checked: false});
    return controls.get(id);
  },
  examinerLines: () => ["Let's talk about music.", "What music do you enjoy?"],
  discussionQuestions: () => ["How has music changed?", "Why do styles change?", "What are the benefits?"],
  clockUpdate() {}, markCurrentPractice() { scenario.practiceMarks++; }, practiceMarks: 0,
  ExaminerAudio: {stop() {}}, LiveExaminer: {speak: turn => turns.push(turn), cancel() {}, stop() {}}
};
scenario.performance = {now: () => scenario.now};
scenario.sectionBalance = () => scenario.deadline === null ? scenario.remaining : scenario.deadline - scenario.now;
scenario.liveAnswerComplete = index => { scenario.advances++; scenario.nextChoice = index; };
scenario.byId("mock-key-field").dataset.saved = "true";
scenario.byId("examiner-voice-toggle").checked = scenario.byId("examiner-live-toggle").checked = true;
const code = fs.readFileSync(path.resolve(__dirname, "../examiner-reader.js"), "utf8");
const reader = vm.runInNewContext(code + "\nExaminerReader", scenario);
const last = () => turns.at(-1);

reader.read();
assert.equal(last().text, "Let's talk about music. What music do you enjoy?");
scenario.now += 500; // Establishing the connection is outside the interview time.
last().onState("speaking");
assert.equal(scenario.practiceMarks, 0, "Connecting and reading do not yet count as a turn");
scenario.now += 300;
last().onState("done");
assert.equal(scenario.practiceMarks, 1, "The completed examiner prompt opens the learner's practice turn");
scenario.now += 1300;
assert.equal(typeof last().onRepeat, "function", "Candidate must be able to request a spoken repetition");
last().onState("checking");
assert.equal(scenario.deadline, null);
assert.equal(reader.active(), true);
assert.equal(scenario.byId("examiner-repeat").disabled, true);
scenario.now += 400;
last().onState("done");
last().onRepeat();
assert.equal(last().text, "Of course. What music do you enjoy?");
assert.equal(scenario.remaining, 6400);
last().onState("speaking");
scenario.now += 3000;
last().onState("done");
assert.equal(scenario.sectionBalance(), 3400);
last().onRepeat();
assert.equal(last().text, "Of course. What music do you enjoy?");
assert.equal(last().voice, "ash");
assert.equal(scenario.advances, 0);

scenario.stage = 6;
scenario.examinerLines = () => ["Let's discuss music more generally.", "How has music changed?"];
reader.read();
assert.equal(last().text, "Let's discuss music more generally. How has music changed?");
assert.deepEqual(last().nextQuestions, ["Why do styles change?", "What are the benefits?"]);
last().onState("done");
last().onRepeat();
assert.equal(last().text, "Of course. How has music changed?");
last().onState("done");
last().onRepeat();
assert.equal(last().text, "Of course. How has music changed?");
assert.equal(last().voice, "ash");
assert.equal(scenario.advances, 0);
last().onState("done");
last().onTurn(1);
assert.equal(scenario.advances, 1);
assert.equal(scenario.nextChoice, 1);
const retired = last();
reader.stop();
retired.onRepeat();
assert.equal(last(), retired);

scenario.paper.manual = true;
reader.read();
assert.equal(last().nextQuestions, undefined, "Hand-picked questions preserve the candidate's order");
reader.stop();
scenario.stage = 4;
scenario.deadline = scenario.now + 120000;
reader.read();
assert.equal(last().onRepeat, undefined, "Protect the Part 2 long turn");
assert.equal(last().longTurn, true);
last().onState("speaking");
scenario.now += 2000;
assert.equal(last().elapsedLongTurnMs(), 0, "The invitation must not shorten the long turn");
last().onState("done");
scenario.now += 65000;
assert.equal(last().elapsedLongTurnMs(), 65000);
assert.equal(scenario.sectionBalance(), 55000);
last().onTurn();
assert.equal(scenario.advances, 2);
console.log("PASS: spoken repeats use the exact question, audible examiner time counts, and the full Part 2 window starts after the invitation.");
