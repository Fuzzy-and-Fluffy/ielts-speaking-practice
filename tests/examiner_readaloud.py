"""Play an OpenAI examiner's questions through a local WebRTC peer, without a microphone or real API."""
import json
import os
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

from seasonal_bank import local_server


BANK = {
    "source": {"name": "Speaking Studio", "season": "2026-09"},
    "part1": [{"topic": topic, "questions": [f"When do you enjoy {topic.lower()}?"]}
              for topic in ("Walking", "Reading", "Singing")],
    "cards": [{"title": "A journey", "prompt": "Describe a journey you enjoyed.",
               "bullets": ["Where you went", "Who joined you"], "bridge": "journeys",
               "discussion": ["Why do people travel?"]}],
}

ANSWER = """async offer => {
    const peer = new RTCPeerConnection();
    let index = testPeers.length;
    testPeers.push(peer);
    peer.ondatachannel = ({channel}) => {
        testChannels[index] = channel;
        channel.onmessage = ({data}) => {
            const event = JSON.parse(data);
            if (event.type === 'response.create') {
                requests.push({index, response: event.response});
                channel.send(JSON.stringify({type: 'output_audio_buffer.started'}));
            }
        };
    };
    await peer.setRemoteDescription({type:'offer', sdp:offer});
    const ctx = window.testAudio || (window.testAudio = new AudioContext());
    const dest = ctx.createMediaStreamDestination();
    const oscillator = ctx.createOscillator();
    const gain = ctx.createGain();
    gain.gain.value = 0.001;
    oscillator.connect(gain).connect(dest);
    oscillator.start();
    peer.addTrack(dest.stream.getAudioTracks()[0], dest.stream);
    await peer.setLocalDescription(await peer.createAnswer());
    if (peer.iceGatheringState !== 'complete') await new Promise(resolve => {
        peer.onicegatheringstatechange = () => {
            if (peer.iceGatheringState === 'complete') resolve();
        };
    });
    return peer.localDescription.sdp;
}"""


def check(browser, url):
    ctx = browser.new_context(locale="en-US")
    page = ctx.new_page()
    signaled, forbidden = [], []
    page.add_init_script("""{
        window.testPeers = []; window.testChannels = []; window.requests = [];
        window.mics = 0; window.examinerPlayers = new Set();
        navigator.mediaDevices.getUserMedia = () => {
            mics++;
            return Promise.reject(new Error("Read-aloud must never request the microphone"));
        };
        const play = HTMLMediaElement.prototype.play;
        HTMLMediaElement.prototype.play = function () {
            if (this.srcObject) examinerPlayers.add(this);
            return play.call(this);
        };
    }""")

    def route_request(route):
        req = route.request
        path = urlsplit(req.url).path
        if not req.url.startswith(url):
            forbidden.append(path)
            route.abort()
        elif path == "/studio-bank.js":
            route.fulfill(content_type="text/javascript", body="const BANK = " + json.dumps(BANK) + ";")
        elif path == "/api/practice-history":
            data = req.post_data_json
            assert req.method == "POST" and (data == {} or set(data) == {"part", "text"})
            route.fulfill(json={"ok": True} if data else {"ok": True, "items": []})
        elif path == "/api/scoring/key-status":
            route.fulfill(json={"ok": True, "saved": False, "supported": False})
        elif path == "/api/voice/session":
            payload = req.post_data_json
            assert payload["consent"] is True and payload["mode"] == "examiner"
            assert payload["apiKey"] == "fixture-voice-key"
            audio = payload["sdp"].split("m=audio ", 1)[1].split("\nm=", 1)[0]
            assert "a=recvonly" in audio and "a=sendrecv" not in audio
            assert "a=ssrc:" not in audio
            signaled.append(payload["voice"])
            answer = page.evaluate(ANSWER, payload["sdp"])
            route.fulfill(json={"ok": True, "sdp": answer, "model": "local-test"})
        elif req.method == "POST" and path not in {
                "/api/scoring/sessions", "/api/scoring/folder-status", "/api/talk-history/sessions"}:
            forbidden.append(path)
            route.abort()
        else:
            route.continue_()

    ctx.route("**/*", route_request)
    page.on("dialog", lambda dialog: dialog.accept())

    def spoken(index):
        page.wait_for_function("i => requests.length > i", arg=index, timeout=18000)
        response = page.evaluate("i => requests[i].response", index)
        assert response["conversation"] == "none" and response["output_modalities"] == ["audio"]
        content = response["input"][0]["content"]
        assert [entry["type"] for entry in content] == ["input_text"]
        return content[0]["text"]

    def finish_utterance(index):
        page.evaluate("""i => testChannels[requests[i].index].send(JSON.stringify({
            type: 'output_audio_buffer.stopped'
        }))""", index)
        page.wait_for_function("i => testChannels[requests[i].index].readyState === 'closed'",
                               arg=index, timeout=8000)

    def current_voice():
        return page.locator("#examiner-voice-name").inner_text().strip().lower()

    try:
        page.goto(url + "#mock")
        page.locator("#language").select_option("en")
        switch = page.locator("#examiner-voice-toggle")
        start = page.locator("#toggle")
        advance = page.locator("#advance")
        expect(switch).not_to_be_checked()
        live = page.locator("#examiner-live-toggle")
        record = page.locator("#mock-record-toggle")
        expect(record).not_to_be_checked()
        expect(live).not_to_be_checked()
        live.check()
        record.check()
        page.locator("#generate").click()
        for control in (switch, live, record):
            expect(control).to_be_checked()
        page.locator("#tab-library").click()
        page.locator("#library-part2").click()
        page.locator("#libraryList").get_by_role("checkbox").first.check()
        page.locator("#buildPicked").click()
        assert page.evaluate("paper.manual")
        for control in (switch, live, record):
            expect(control).to_be_checked()
        page.locator("#mock-once-key").fill("one-session-test-key")
        assert not signaled and page.evaluate("mics") == 0
        page.reload()
        for control in (switch, live, record):
            expect(control).to_be_checked()
        expect(page.locator("#mock-once-key")).to_have_value("")
        assert not signaled and not forbidden and page.evaluate("mics") == 0
        switch.uncheck()
        record.uncheck()
        page.reload()
        for control in (switch, live, record):
            expect(control).not_to_be_checked()
        assert not signaled and not forbidden and page.evaluate("mics") == 0
        start.click()
        advance.click()
        for _ in range(3):
            advance.click()
        start.click()
        page.evaluate("deadline = performance.now() - 10; clockUpdate()")
        assert page.evaluate("stage") == 4, "Silent mock keeps its manual Part 2 ending"
        assert not signaled and page.evaluate("mics") == 0
        page.locator("#mock-end").click()
        page.locator("#generate").click()

        switch.check()
        once = page.locator("#mock-once-key")
        once.fill("fixture-voice-key")
        label = current_voice()
        assert not signaled
        start.click()
        opening = spoken(0)
        assert "full name" in opening.lower() and "[your name]" not in opening.lower()
        assert len(signaled) == 1 and signaled[0] in label
        first_voice = signaled[0]
        page.wait_for_function("[...examinerPlayers].some(audio => audio.currentTime > .08 && !audio.paused)")
        assert page.evaluate("mics") == 0
        finish_utterance(0)
        advance.click()
        selected = page.locator("#words .lead").inner_text()
        assert selected in spoken(1)
        # Two real clock updates and language rerenders must not request more audio.
        page.locator("#language").select_option("zh")
        page.locator("#language").select_option("en")
        page.wait_for_timeout(1150)
        assert len(signaled) == 2 and page.evaluate("requests.length") == 2
        start.click()  # Pause an active spoken question.
        page.wait_for_function("testChannels[1].readyState === 'closed'")
        assert page.evaluate("[...examinerPlayers].every(a => a.paused || !a.srcObject)")
        # Choose another question while paused and explicitly resume it.
        page.locator("#nextQ").click()
        assert len(signaled) == 2
        start.click()
        selected = page.locator("#words .lead").inner_text()
        assert selected in spoken(2)
        page.locator("#tab-library").click()
        page.wait_for_function("testChannels[2].readyState === 'closed'")
        assert page.evaluate("[...examinerPlayers].every(a => a.paused || !a.srcObject)")
        assert set(signaled) == {first_voice}

        page.locator("#generate").click()
        expect(switch).to_be_checked()
        once.fill("fixture-voice-key")
        start.click()
        assert "full name" in spoken(3).lower()
        assert signaled[3] != first_voice and signaled[3] in current_voice()
        finish_utterance(3)
        advance.click()
        assert page.locator("#words .lead").inner_text() in spoken(4)
        finish_utterance(4)
        previous = page.locator("#words .lead").inner_text()
        page.evaluate("deadline -= 31_000; clockUpdate()")
        assert page.locator("#words .lead").inner_text() == previous
        assert len(signaled) == 5, "Part 1 pacing must not interrupt or change the question"

        advance.click()
        assert BANK["cards"][0]["prompt"] in spoken(5)
        finish_utterance(5)
        advance.click()  # Private Part 2 preparation.
        assert page.evaluate("stage") == 3 and len(signaled) == 6
        advance.click()
        invitation = spoken(6)
        assert "begin" in invitation.lower()
        assert all(bullet not in invitation for bullet in BANK["cards"][0]["bullets"])
        assert page.evaluate("deadline === null && Math.ceil(remaining / 1000) === 120")
        finish_utterance(6)
        assert page.evaluate("deadline !== null && sectionBalance() > 118000")
        page.evaluate("deadline = performance.now() - 10; clockUpdate(); clockUpdate()")
        assert "thank you" in spoken(7).lower()
        assert page.evaluate("stage") == 5 and len(signaled) == 8
        assert len(set(signaled[3:])) == 1
        assert page.evaluate("mics") == 0 and not forbidden, forbidden
    finally:
        ctx.close()


if __name__ == "__main__":
    with local_server() as url, sync_playwright() as pw:
        browser = pw.chromium.launch(channel=os.environ.get("IELTS_BROWSER", "chrome"))
        try:
            check(browser, url)
        finally:
            browser.close()
    print("PASS: real receive-only examiner audio, verbatim paper questions, stable random voice, cancellation and no microphone or provider calls.")
