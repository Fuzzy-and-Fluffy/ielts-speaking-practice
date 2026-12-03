// Exercise the actual WebView2 startup script, independent of OS policy for desktop automation.
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const assert = require("node:assert/strict");
const script = fs.readFileSync(path.join(__dirname, "appearance.js"), "utf8");
const messages = [];
let change;
function store() {
    const values = new Map();
    return {getItem: (key) => values.get(key), setItem: (key, value) => values.set(key, value), values};
}
function load(shared, origin, target, launch, language, size, voice, examinerMode = "off", recordInterview = "off", talkModel = "") {
    change = null;
    const window = {}; window.top = window;
    vm.runInNewContext(script.replace("__ORIGIN__", target).replace("__LAUNCH__", launch)
        .replace("__LANGUAGE__", language).replace("__SIZE__", size).replace("__VOICE__", voice)
        .replace("__TALK_MODEL__", talkModel).replace("__EXAMINER_MODE__", examinerMode).replace("__RECORD_INTERVIEW__", recordInterview), {
            window, location: {origin}, ...shared, chrome: {webview: {postMessage: (m) => messages.push(m)}},
            document: {addEventListener: (_, callback) => { change = callback; }}
        });
}
let shared = {localStorage:store(), sessionStorage:store()};
const first = "http://localhost:41000", second = "http://localhost:41001";
load(shared, first, first, "first", "", "", "");
assert.equal(shared.localStorage.getItem("ielts.talkModel"),undefined);
shared.localStorage.setItem("ielts.talkModel","gpt-realtime-2.1-mini");
shared.localStorage.setItem("ielts.lang","en");
load(shared, first, first, "upgrade", "", "", "");
assert.equal(shared.localStorage.getItem("ielts.talkModel"),"gpt-realtime-2.1-mini");
assert.equal(shared.localStorage.getItem("ielts.lang"),"en");
for (const [id, value] of [["language","zh"],["size","112"],["ai-key","synthetic"],["size","invalid"]])
    change({target:{id,value}});
change({target:{id:"talk-voice",selectedIndex:9,value:"cedar"}});
change({target:{id:"talk-voice",selectedIndex:-1,value:""}});
change({target:{id:"talk-model",value:"gpt-live-1.1"}});
change({target:{id:"talk-model",value:"unknown"}});
assert.deepEqual(messages, ["lang=zh","size=112","voice=cedar","talkModel=gpt-live-1.1"]);
shared = {localStorage:store(), sessionStorage:store()};
load(shared, second, second, "second", "zh", "112", "cedar", "live", "on", "gpt-live-1.1");
assert.deepEqual([...shared.localStorage.values], [["ielts.lang","zh"],["ielts.size","112"],["ielts.voice","cedar"],
    ["ielts.talkModel","gpt-live-1.1"],["ielts.examinerMode","live"],["ielts.recordInterview","on"]]);
shared.localStorage.setItem("ielts.lang","en");
shared.localStorage.setItem("ielts.examinerMode","read");
load(shared, second, second, "second", "zh", "112", "cedar");
assert.equal(shared.localStorage.getItem("ielts.lang"),"en");
assert.equal(shared.localStorage.getItem("ielts.examinerMode"),"read");
assert.equal(shared.localStorage.getItem("ielts.recordInterview"),"on");
load(shared, second, second, "third", "zh", "112", "cedar", "off", "off");
assert.equal(shared.localStorage.getItem("ielts.examinerMode"),"off");
assert.equal(shared.localStorage.getItem("ielts.recordInterview"),"off");
load(shared, first, second, "second", "zh", "112", "cedar");
assert.equal(change,null);
console.log("PASS: appearance and examiner preferences restore across ports, respect reload and explicit off; key isolation and exact-origin checks pass.");
