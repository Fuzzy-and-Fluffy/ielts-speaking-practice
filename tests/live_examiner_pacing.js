/* Exercise the real channel handler with controlled VAD events, microphone stats and time. */
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const source = fs.readFileSync(path.join(__dirname, "../live-examiner.js"), "utf8");

async function scenario(body, paced = true, recognize = false, nextQuestions, mode = {}) {
  let now = 0, serial = 0, callbacks = 0, tag, level = 0, energy = 0, lastSample = 0, dataChannel;
  let statsAvailable = true, repeats = 0;
  const requests = [], states = [], choices = [], clientEvents = [];
  const timers = new Map();
  const track = {enabled: true, stop() {}};
  const media = {getAudioTracks: () => [track], getTracks: () => [track]};
  class Peer {
    addTrack() {}
    createDataChannel() {
      dataChannel = {readyState: "open", close() {}, send(raw) {
        const event = JSON.parse(raw);
        clientEvents.push(event.type);
        if (event.type === "response.create") {
          requests.push(event.response);
          if (event.response.metadata.examinerTurn) tag = event.response.metadata.examinerTurn;
        }
      }};
      return dataChannel;
    }
    async createOffer() { return {sdp: "fixture"}; }
    async setLocalDescription() {}
    async setRemoteDescription() { dataChannel.onopen(); }
    async getStats() {
      if (!statsAvailable) return new Map();
      accumulate();
      return new Map([["mic", {type: "media-source", kind: "audio", audioLevel: level,
        timestamp: now, totalSamplesDuration: now / 1000, totalAudioEnergy: energy}]]);
    }
    close() {}
  }
  function accumulate() {
    energy += (now - lastSample) / 1000 * level ** 2;
    lastSample = now;
  }
  const runtime = vm.createContext({
    window: {addEventListener() {}}, navigator: {mediaDevices: {getUserMedia: async () => media}},
    t: en => en, Audio: class { pause() {} }, RTCPeerConnection: Peer, AbortController,
    fetch: async () => ({ok: true, json: async () => ({ok: true, sdp: "fixture"})}),
    performance: {now: () => now},
    setTimeout(fn, wait) { const id = ++serial; timers.set(id, {fn, due: now + wait}); return id; },
    clearTimeout(id) { timers.delete(id); }
  });
  const audio = fs.readFileSync(path.join(__dirname, "../examiner-audio.js"), "utf8");
  const examiner = vm.runInContext(audio + "\n" + source + "\nLiveExaminer;", runtime);
  function emit(type, data = {}) { dataChannel.onmessage({data: JSON.stringify({type, ...data})}); }
  async function advance(ms) {
    const until = now + ms;
    while (true) {
      const next = [...timers].sort((a, b) => a[1].due - b[1].due)[0];
      if (!next || next[1].due > until) break;
      now = next[1].due;
      timers.delete(next[0]);
      await next[1].fn();
      await Promise.resolve();
    }
    now = until;
  }
  await examiner.speak({text: "How do you get to work?", voice: "ash", part1Pacing: paced, ...mode,
    onState(state) { states.push(state); }, onTurn(index) { callbacks++; choices.push(index); }, nextQuestions,
    onRepeat: recognize ? () => { repeats++; } : undefined});
  assert.ok(tag, "examiner requested a response");
  emit("response.created", {response: {id: "r", metadata: {examinerTurn: tag}}});
  emit("response.done", {response: {id: "r", status: "completed"}});
  emit("output_audio_buffer.stopped", {response_id: "r"});
  await advance(250);
  assert.equal(track.enabled, true, "candidate listening phase started");
  const vad = (kind, id = "a") => emit("input_audio_buffer." + kind, {item_id: id});
  await body({vad, advance, requests, states, choices, clientEvents, emit, track, repeats: () => repeats, count: () => callbacks, stop: () => examiner.stop(),
    volume: n => { accumulate(); level = n; }, stats: enabled => {statsAvailable = enabled;}});
}

function resolveIntent(emit, request, label, id = "decision") {
  const metadata = request.metadata;
  emit("response.created", {response:{metadata, id}});
  emit("response.done", {response:{metadata, id, status:"completed",
    output:[{type:"message", content:[{type:"output_text", text:label}]}]}});
}

const cases = [
  ["short opening proceeds promptly on a committed name over a steady background", async ({vad, advance, volume, requests, emit, count}) => {
    volume(.04); await advance(1500);
    vad("speech_started"); vad("speech_stopped"); vad("committed"); await advance(1200);
    assert.equal(requests.length, 2);
    const metadata = requests[1].metadata;
    emit("response.created", {response:{id:"name", metadata}});
    emit("response.output_text.done", {response_id:"name", output_index:0, content_index:0, text:"ANSWER"});
    emit("response.done", {response:{id:"name", metadata, status:"completed", output:[{type:"message", content:[{text:"ANSWER"}]}]}});
    assert.equal(count(), 1);
  }, true, true, undefined, {opening:true}],
  ["first name committed without an onset is classified from the opening alone", async ({vad, advance, requests, emit, repeats}) => {
    vad("committed","name-without-onset"); await advance(1000);
    assert.equal(requests.length, 2);
    assert.deepEqual(requests[1].input, [{type:"item_reference", id:"name-without-onset"}]);
    resolveIntent(emit,requests[1],"REPEAT"); assert.equal(repeats(),1);
  }, true, true, undefined, {opening:true}],
  ["missed name requests a real audio commit before using the model", async ({volume, vad, advance, requests, clientEvents, emit, count}) => {
    await advance(100); volume(.05); await advance(1200); volume(0); await advance(6400);
    assert.equal(requests.length, 1);
    assert.equal(clientEvents.filter(type=>type==="input_audio_buffer.commit").length, 1);
    vad("committed","recovered-name");
    assert.equal(requests[1].input[0].id,"recovered-name");
    resolveIntent(emit,requests[1],"ANSWER"); assert.equal(count(),1);
  }, true, true, undefined, {opening:true}],
  ["steady microphone background allows a confirmed long-turn finish", async ({volume,vad,advance,requests,emit,count}) => {
    volume(.04); await advance(2000); vad("speech_started"); vad("committed"); await advance(3200);
    assert.equal(requests.length,2); resolveIntent(emit,requests[1],"COMPLETE"); assert.equal(count(),1);
  }, false, false, undefined, {longTurn:true,elapsedLongTurnMs:()=>75000}],
  ...[["FINISHED",25000,1], ["CONTINUE",80000,0], ["COMPLETE",90000,1], ["COMPLETE",30000,0]].map(([label,elapsed,expected]) =>
    ["long turn " + label + " at " + elapsed, async ({vad, advance, requests, emit, track, count}) => {
      await advance(5000); assert.equal(requests.length, 1, "do not bill for silence");
      vad("speech_started"); vad("committed"); await advance(400);
      assert.equal(count(), 0); assert.equal(requests.length, 1, "no decision on a short hesitation");
      await advance(2600); assert.equal(requests.length, 2); assert.equal(track.enabled, true);
      resolveIntent(emit, requests[1],label);
      assert.equal(count(), expected);
      await advance(12000); assert.equal(requests.length, 2, "same phrase is checked once");
    }, false, false, undefined, {longTurn:true, elapsedLongTurnMs:()=>elapsed}]),
  ["long turn ignores an obsolete completion when the speaker continues", async ({vad, advance, requests, emit, count}) => {
    vad("speech_started"); vad("committed"); await advance(2800);
    assert.equal(requests.length, 2);
    vad("speech_started","b"); resolveIntent(emit, requests[1], "FINISHED");
    assert.equal(count(), 0);
    vad("committed","b"); await advance(2700);
    assert.equal(requests.length, 3);
    resolveIntent(emit, requests[2], "COMPLETE","decision2");
    assert.equal(count(), 1);
  }, false, false, undefined, {longTurn:true,elapsedLongTurnMs:()=>80000}],
  ["optional Part 2 request failure keeps the floor until the timer, without retrying", async ({vad, advance, requests, emit, track, states, count}) => {
    vad("speech_started"); vad("committed"); await advance(2800);
    const metadata = requests[1].metadata;
    emit("error", {error:{event_id:metadata.answerIntent,code:"rate_limit_exceeded"}});
    assert.equal(states.at(-1),"done"); assert.equal(track.enabled,true);
    resolveIntent(emit, requests[1], "FINISHED");
    vad("speech_started","b"); vad("committed","b"); await advance(11000);
    assert.equal(count(),0); assert.equal(requests.length,2);
    emit("error", {error:{code:"server_error"}});
    assert.equal(states.at(-1),"error", "a session-wide error must still be reported");
  }, false, false, undefined, {longTurn:true,elapsedLongTurnMs:()=>80000}],
  ...["ANSWER 2", "ANSWER", "ANSWER 0", "ANSWER 3", "ANSWER 1.5", "ANSWER generated question?", "REPEAT"].map(label =>
    ["bank selection " + label, async ({vad, requests, emit, choices, repeats}) => {
      vad("speech_started"); vad("committed");
      assert.equal(requests.length, 2);
      const [audio, bank] = requests[1].input;
      assert.deepEqual(audio, {type: "item_reference", id: "a"});
      assert.equal(bank.content[0].type, "input_text");
      assert.deepEqual(JSON.parse(bank.content[0].text.split("\n")[1]), [
        {number: 1, question: "How can cities reduce traffic?"}, {number: 2, question: "Why do some people walk?"}
      ]);
      resolveIntent(emit, requests[1], label);
      assert.equal(repeats(), label === "REPEAT" ? 1 : 0);
      assert.deepEqual(choices, label === "REPEAT" ? [] : [label === "ANSWER 2" ? 1 : undefined]);
    }, false, true, ["How can cities reduce traffic?", "Why do some people walk?"]]),
  ["recognize only committed audio from this answer in speech order", async ({vad, advance, requests, emit, count, repeats}) => {
    vad("speech_started", "a"); vad("speech_stopped", "a");
    vad("speech_started", "b"); vad("committed", "b"); vad("committed", "a");
    await advance(3000);
    assert.equal(count(), 0);
    const intent = requests[1];
    assert.equal(intent.conversation, "none");
    assert.equal(JSON.stringify(intent.output_modalities), '["text"]');
    assert.equal(JSON.stringify(intent.input), JSON.stringify(["a","b"].map(id => ({type:"item_reference",id}))));
    resolveIntent(emit, intent, "REPEAT"); resolveIntent(emit, intent, "REPEAT");
    assert.equal(repeats(), 1); assert.equal(count(), 0);
  }, true, true],
  ["silence incurs no intent call", async ({advance, requests, count, repeats}) => {
    await advance(12500);
    assert.equal(count(), 1); assert.equal(repeats(), 0); assert.equal(requests.length, 1);
  }, true, true],
  ["clearly audible answer with missing server audio stays on the question", async ({volume, advance, requests, count, states}) => {
    await advance(100); volume(.05); await advance(2500); volume(0); await advance(13000);
    assert.equal(count(), 0); assert.equal(requests.length, 1); assert.equal(states.at(-1), "error");
  }, true, true],
  ["a quiet voice with repeated rises and missing VAD retains the question", async ({volume, advance, requests, count, states}) => {
    await advance(1000);
    for (let sample = 0; sample < 8; sample++) {
      volume(sample % 2 ? .003 : .0075);
      await advance(350);
    }
    volume(0); await advance(11000);
    assert.equal(count(), 0); assert.equal(requests.length, 1); assert.equal(states.at(-1), "error");
  }, true, true],
  ["a step in background noise still advances without a paid decision", async ({volume, advance, requests, count}) => {
    volume(.0005); await advance(1800); volume(.007); await advance(10500);
    assert.equal(count(), 1); assert.equal(requests.length, 1);
  }, true, true],
  ["failed decision leaves question in place", async ({vad, advance, requests, emit, states, count}) => {
    vad("speech_started"); vad("committed"); await advance(2600);
    resolveIntent(emit, requests[1], "unknown");
    assert.equal(states.at(-1), "error"); assert.equal(count(), 0);
  }, true, true],
  ["stopped session ignores late classification", async ({vad, advance, requests, emit, stop, count, repeats}) => {
    vad("speech_started"); vad("committed"); await advance(2600); stop();
    resolveIntent(emit, requests[1], "REPEAT");
    assert.equal(repeats(), 0); assert.equal(count(), 0);
  }, true, true],
  ["unanswered classifier timeout retains current question", async ({vad, advance, count, states}) => {
    vad("speech_started"); vad("committed"); await advance(20000);
    assert.equal(count(), 0); assert.equal(states.at(-1), "error");
  }, true, true],
  ["short hesitation and resumed answer", async ({vad, advance, count}) => {
    vad("speech_started"); vad("speech_stopped"); vad("committed");
    await advance(1800);
    assert.equal(count(), 0, "candidate can still continue after first endpoint");
    vad("speech_started", "b");
    await advance(3500);
    assert.equal(count(), 0, "new speech cancels pending advance");
    vad("speech_stopped", "b"); vad("committed", "b");
    await advance(2600);
    assert.equal(count(), 1);
  }],
  ["unanswered question", async ({advance, count}) => {
    await advance(11000); assert.equal(count(), 0);
    await advance(1500); assert.equal(count(), 1, "initial silence advances once");
    await advance(60000); assert.equal(count(), 1);
  }],
  ["quiet room with fan noise", async ({advance, count, volume}) => {
    volume(.006); await advance(12300); assert.equal(count(), 1, "room noise alone advances");
  }],
  ["background fan starts during an unanswered question", async ({advance, count, volume}) => {
    volume(.0005); await advance(1800); volume(.007); await advance(10500);
    assert.equal(count(), 1, "later room noise must not hold the question indefinitely");
  }],
  ["resumed speech over a newly audible fan", async ({vad, advance, count, volume}) => {
    volume(.0005); await advance(1800); volume(.007); await advance(1000);
    vad("speech_started"); volume(.06); await advance(800); volume(.007);
    vad("speech_stopped"); vad("committed"); await advance(2000);
    volume(.03); await advance(3000); assert.equal(count(), 0);
    volume(.007); await advance(2900); assert.equal(count(), 1);
  }],
  ["responding in a room with background noise", async ({advance, count, volume, vad}) => {
    volume(.005); await advance(1500);
    volume(.04); vad("speech_started"); await advance(7000); assert.equal(count(), 0);
    volume(.007); await advance(9000); assert.equal(count(), 1, "lost stop ends in room noise");
  }],
  ["verified Part 1 answer releases over a loud room tone present before speech", async ({advance, count, volume, vad}) => {
    volume(.04); await advance(2000);
    vad("speech_started"); volume(.09); await advance(1200);
    volume(.04); await advance(1100); vad("speech_stopped"); vad("committed");
    await advance(3500); assert.equal(count(), 1);
  }],
  ["observed trailing quiet counts toward Part 1 grace when the provider endpoint arrives late", async ({advance, count, volume, vad}) => {
    volume(.001); await advance(1000);
    vad("speech_started"); volume(.09); await advance(1200);
    volume(.001); await advance(2300);
    assert.equal(count(), 0, "local silence alone cannot release a known speaking item");
    vad("speech_stopped"); vad("committed");
    await advance(1050); assert.equal(count(), 1, "do not wait a second full grace period");
  }],
  ["a fresh answer continuation vetoes credited lead-out silence even before VAD", async ({advance, count, volume, vad}) => {
    volume(.001); await advance(1100);
    vad("speech_started"); volume(.08); await advance(1000);
    volume(.001); await advance(2300); vad("speech_stopped"); vad("committed");
    await advance(400); volume(.06); await advance(3000);
    assert.equal(count(), 0, "pending endpoint cannot cut audible resumed speech");
    vad("speech_started", "b"); await advance(600); volume(.001);
    vad("speech_stopped", "b"); vad("committed", "b"); await advance(3200);
    assert.equal(count(), 1);
  }],
  ["steady hum after a completed spoken answer", async ({advance, count, volume, vad}) => {
    volume(.06); vad("speech_started"); await advance(3500);
    volume(.0099); vad("speech_stopped"); vad("committed"); await advance(9000);
    assert.equal(count(), 1, "steady weak hum cannot keep prior speech latched");
  }],
  ["weak but modulated answer missing both VAD edges", async ({advance, count, volume}) => {
    await advance(11000);
    for (let i = 0; i < 40; i++) {
      volume(i % 2 ? .003 : .0075);
      await advance(350);
      assert.equal(count(), 0, "repeated rises in a quiet voice protect the turn");
    }
    volume(.003); await advance(6000); assert.equal(count(), 1);
  }],
  ["VAD stopped without commit", async ({vad, advance, count}) => {
    vad("speech_started"); vad("speech_stopped");
    await advance(6500); assert.equal(count(), 1);
  }],
  ["late commit from earlier phrase", async ({vad, advance, count}) => {
    vad("speech_started"); vad("speech_stopped"); vad("speech_started", "b");
    vad("committed"); await advance(7000); assert.equal(count(), 0);
    vad("committed", "b"); await advance(3000); assert.equal(count(), 1);
  }],
  ["stuck speech event with measured silence", async ({vad, advance, count, volume}) => {
    volume(.1); vad("speech_started"); await advance(35000); assert.equal(count(), 0, "keep listening to speech");
    volume(0); await advance(15000); assert.equal(count(), 1, "sustained measured silence releases stuck speech");
  }],
  ["speech at the initial deadline without VAD", async ({advance, count, volume}) => {
    await advance(11900); volume(.07); await advance(14000);
    assert.equal(count(), 0, "audible answer continues despite missing onset");
    volume(0); await advance(8500); assert.equal(count(), 1);
  }],
  ["speech resumes before a delayed VAD start", async ({vad, advance, count, volume}) => {
    vad("speech_started"); vad("speech_stopped"); vad("committed");
    await advance(2052); volume(.07); await advance(690); vad("speech_started", "b");
    assert.equal(count(), 0, "resumed voice protects the grace deadline");
    await advance(3000); volume(0); vad("speech_stopped", "b"); vad("committed", "b");
    await advance(2800); assert.equal(count(), 1);
  }],
  ["speech resumes before an uncommitted stop expires", async ({vad, advance, count, volume}) => {
    vad("speech_started"); vad("speech_stopped");
    await advance(5950); volume(.04); await advance(5000); assert.equal(count(), 0);
    volume(0); await advance(8500); assert.equal(count(), 1);
  }],
  ["missing samples cannot prove an active answer ended", async ({vad, advance, count, volume, stats}) => {
    volume(.04); vad("speech_started"); await advance(1500);
    stats(false); await advance(18000); assert.equal(count(), 0);
    stats(true); volume(0); await advance(12000); assert.equal(count(), 1);
  }],
  ["released mic", async ({vad, advance, count, stop}) => {
    vad("speech_started"); vad("committed"); stop(); await advance(30000); assert.equal(count(), 0);
  }],
  ["other sections", async ({advance, count}) => {
    await advance(50000); assert.equal(count(), 0);
  }, false]
];
(async () => {
  for (const [name, body, paced, recognize, nextQuestions, mode] of cases) {
    try { await scenario(body, paced, recognize, nextQuestions, mode); console.log("PASS", name); }
    catch (e) { console.error("FAIL", name + ":", e.message); process.exitCode = 1; }
  }
})();
