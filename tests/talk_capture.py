"""Recover an interrupted chunk acknowledgement and listen to both saved PCM tracks."""
import cmath
from array import array
import io
import math
import os
import wave

from playwright.sync_api import sync_playwright
from seasonal_bank import local_server


def tone(samples, frequency, rate):
    step = -2j * math.pi * frequency / rate
    return abs(sum(sample * cmath.exp(step * i) for i, sample in enumerate(samples))) / len(samples)


def run(browser, url):
    page = browser.new_page()
    page.goto(url)
    page.locator("#tab-talk").click()
    attempts = []

    def lose_first_receipt(route):
        receipt = route.fetch()
        assert receipt.ok
        attempts.append(1)
        if len(attempts) == 1:
            route.fulfill(status=503, json={"ok": False})
        else:
            route.fulfill(response=receipt)

    page.route("**/api/talk-history/*/chunks/0", lose_first_receipt)
    session = page.evaluate("""async () => {
        const deadline = new Promise((_, reject) => setTimeout(() => reject(Error('Capture setup timed out')), 15000));
        const synth = window.sourceAudio = new AudioContext({sampleRate:24000});
        await Promise.race([synth.resume(), deadline]);
        function source(hz, learner) {
          const osc = synth.createOscillator(), gain = synth.createGain();
          const target = synth.createMediaStreamDestination();
          osc.frequency.value = hz; gain.gain.value = .1;
          if (learner) { window.micOsc = osc; window.micGain = gain; }
          osc.connect(gain).connect(target); osc.start(); return target.stream;
        }
        const capture = window.fixture = new TalkCapture(() => {});
        capture.opening = capture.open(source(440, true));
        await Promise.race([capture.opening, deadline]);
        capture.attachPartner(source(1200));
        const zero = capture.context.currentTime;
        await capture.startMediaClock({connectionState:'connected',getStats:async () => new Map([['audio',{
          type:'outbound-rtp',kind:'audio',packetsSent: capture.context.currentTime > zero+.04 ? 1 : 0
        }]])});
        return capture.id;
    }""")
    page.wait_for_function("fixture.failed && fixture.position() >= 1050")
    page.evaluate("""() => {
        fixture.retry();
        const time = sourceAudio.currentTime + .25;
        window.base = fixture.position() + 250;
        micGain.gain.setValueAtTime(0,time+.55);
        micOsc.frequency.setValueAtTime(880,time+.90);
        micGain.gain.setValueAtTime(.1,time+.90);
        micGain.gain.setValueAtTime(0,time+1.60);
        micOsc.frequency.setValueAtTime(660,time+2.1);
        micGain.gain.setValueAtTime(.1,time+2.1);
    }""")
    page.wait_for_function("fixture.frames * 1000/24000 > base+2900")
    page.evaluate("""() => {
        const epoch = Math.round((fixture.mediaEpoch - fixture.firstFrame/24000)*1000);
        window.expectedStart = base+60;
        const original = fixture.position.bind(fixture);
        // Replay real media timestamps with controlled event-loop delays.
        function turn(id, begin, end, lateStart, lateEnd) {
          fixture.position = () => base+begin+lateStart;
          fixture.observe({type:'input_audio_buffer.speech_started',item_id:id,audio_start_ms:base+begin-epoch});
          fixture.position = () => base+end+lateEnd;
          fixture.observe({type:'input_audio_buffer.speech_stopped',item_id:id,audio_end_ms:base+end-epoch});
        }
        turn('first',60,460,300,800);          // Delayed stop lands in the 880 Hz answer.
        turn('silence',590,800,100,20);        // No learner audio at all.
        turn('both-late',950,1350,1000,900);   // Both callbacks too stale to cross-check.
        turn('recovered',2200,2600,300,40);    // Next turn is back in sync.
        fixture.position = original;
    }""")
    page.evaluate("async () => { await fixture.finish(null); await sourceAudio.close(); }")
    page.wait_for_function("fixture.saved && fixture.queue.length === 0 && !fixture.writing && !fixture.failed")
    assert len(attempts) == 2
    base = url.rstrip("/") + "/api/talk-history/" + session

    def read(action, data):
        reply = page.request.post(base + "/" + action, data=data, headers={"Origin":url.rstrip("/")})
        assert reply.ok, (reply.status, reply.body()[:200])
        return reply

    data = read("detail", {}).json()
    assert data["status"] == "complete" and [m["id"] for m in data["turns"]] == ["first", "recovered"], data
    marker, next_turn = data["turns"]
    assert marker["startMs"] == page.evaluate("expectedStart")
    assert marker["endMs"] - marker["startMs"] == 400
    assert 0 < marker["endMs"] < next_turn["startMs"] < next_turn["endMs"] <= data["durationMs"]
    strengths = {}
    for track in ["learner", "mix"]:
        clip = read("audio", {"track":track, "startMs":marker["startMs"], "endMs":marker["endMs"]})
        with wave.open(io.BytesIO(clip.body())) as wav:
            assert wav.getframerate() == 24000 and wav.getnframes() == 9600
            pcm = array("h")
            pcm.frombytes(wav.readframes(wav.getnframes()))
            strengths[track] = [tone(pcm, hz, 24000) for hz in (440, 1200)]
    assert min(strengths["mix"]) > 300 and strengths["learner"][0] > 600, strengths
    assert strengths["learner"][1] < strengths["mix"][1] / 10, strengths
    clip = read("audio", {"track":"learner", "startMs":next_turn["startMs"], "endMs":next_turn["endMs"]})
    with wave.open(io.BytesIO(clip.body())) as wav:
        pcm = array("h", wav.readframes(wav.getnframes()))
        assert tone(pcm, 660, 24000) > 600 and tone(pcm, 880, 24000) < 100
    page.close()
    print("PASS: 800 ms delayed stop still replays original 440 Hz learner turn, silence/stale pair omitted; next turn recovers at 660 Hz; mix and retry verified.")


if __name__ == "__main__":
    with local_server() as entry, sync_playwright() as pw:
        browser = pw.chromium.launch(channel=os.environ.get("IELTS_BROWSER", "chrome"),
                                     args=["--autoplay-policy=no-user-gesture-required"])
        try:
            run(browser, entry)
        finally:
            browser.close()
