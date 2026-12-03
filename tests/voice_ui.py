"""Exercise the voice screen with a synthetic microphone and a local WebRTC peer."""
import io
import os
import wave

from playwright.sync_api import expect, sync_playwright

from seasonal_bank import local_server


def check(browser, url):
    ctx = browser.new_context(locale="zh-CN", permissions=["microphone"])
    page = ctx.new_page()
    setup_calls = []
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    # Block all external calls. The answering WebRTC peer is in the same browser.
    ctx.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
    ctx.route("**/api/scoring/key-status", lambda route: route.fulfill(
        json={"ok": True, "supported": False, "saved": False}))
    page.add_init_script("""{
        window.mics = [];
        const capture = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
        navigator.mediaDevices.getUserMedia = async request => {
            const stream = await capture(request);
            window.mics.push(stream);
            if (window.holdMic) await new Promise(resolve => {window.releaseMic = resolve;});
            return stream;
        };
    }""")

    def answer(route):
        payload = route.request.post_data_json
        setup_calls.append(payload["voice"])
        assert payload["consent"] is True and payload["apiKey"] == "synthetic-for-test"
        if page.evaluate("window.failHandshake === true"):
            route.fulfill(status=429, json={"ok": False, "error": "test quota"})
            return
        sdp = page.evaluate("""async offer => {
            const peer = window.answeringPeer = new RTCPeerConnection();
            peer.ondatachannel = ({channel}) => { window.assistantEvents = channel; };
            await peer.setRemoteDescription({type:"offer",sdp:offer});
            const audio = window.audioTestContext = new AudioContext();
            const output = audio.createMediaStreamDestination();
            const osc = window.testOscillator = audio.createOscillator();
            const gain = audio.createGain();
            gain.gain.value = 0.001;
            osc.connect(gain).connect(output);
            osc.start();
            peer.addTrack(output.stream.getAudioTracks()[0], output.stream);
            await peer.setLocalDescription(await peer.createAnswer());
            if (peer.iceGatheringState !== "complete") await new Promise(resolve => {
                peer.onicegatheringstatechange = () => {
                    if (peer.iceGatheringState === "complete") resolve();
                };
            });
            return peer.localDescription.sdp;
        }""", payload["sdp"])
        route.fulfill(json={"ok": True, "sdp": sdp, "model": payload["model"]})

    ctx.route("**/api/voice/session", answer)
    try:
        page.goto(url)
        page.locator("#tab-talk").click()
        page.locator("#talk-model").select_option("gpt-realtime-2.1")
        expect(page.locator("#talk-status")).to_be_visible()
        expect(page.locator("#talk-notice")).to_contain_text("OpenAI")
        expect(page.locator("#talk-key")).to_be_visible()
        expect(page.locator("#talk-start")).to_be_disabled()
        voice = page.get_by_role("combobox", name="AI 音色")
        expect(voice).to_have_value("alloy")
        assert voice.locator("option").evaluate_all("opts => opts.map(o => o.value)") == [
            "alloy", "ash", "ballad", "coral", "echo", "sage", "shimmer", "verse", "marin", "cedar"]
        voice.select_option("cedar")
        assert not setup_calls and page.evaluate("mics.length") == 0

        page.locator("#talk-key").fill("synthetic-for-test")
        page.locator("#talk-start").click()
        expect(page.locator("#talk-status")).to_contain_text("正在听", timeout=20000)
        assert setup_calls == ["cedar"]
        expect(voice).to_be_disabled()
        assert page.locator("#talk-key").input_value() == ""
        page.wait_for_function("document.querySelector('#talk-output').srcObject?.getAudioTracks().length === 1")
        expect(page.locator("#talk-review")).to_be_disabled()
        page.evaluate("""assistantEvents.send(JSON.stringify({type:"output_audio_buffer.started"}))""")
        expect(page.locator("#talk-status")).to_contain_text("AI 正在说话")
        page.evaluate("""assistantEvents.send(JSON.stringify({type:"output_audio_buffer.stopped"}))""")
        expect(page.locator("#talk-status")).to_contain_text("正在听")
        page.locator("#talk-mute").click()
        expect(page.locator("#talk-mute")).to_have_attribute("aria-pressed", "true")
        assert page.evaluate("mics[0].getAudioTracks()[0].enabled === false")
        page.locator("#talk-mute").click()
        page.evaluate("""assistantEvents.send(JSON.stringify({type:"input_audio_buffer.committed", item_id:"fake1"}))""")
        expect(page.locator("#talk-review")).to_be_enabled()
        page.locator("#tab-library").click()
        assert page.evaluate("mics[0].getTracks().every(t=>t.readyState==='ended')")
        assert page.evaluate("document.querySelector('#talk-output').srcObject===null")
        page.evaluate("""answeringPeer.close(); testOscillator.stop(); audioTestContext.close();""")

        page.locator("#tab-talk").click()
        page.evaluate("window.holdMic = true")
        page.locator("#talk-key").fill("synthetic-for-test")
        page.locator("#talk-start").click()
        page.wait_for_function("typeof releaseMic === 'function'")
        page.locator("#tab-mock").click()
        page.evaluate("releaseMic(); window.holdMic = false")
        page.wait_for_function("mics[1].getTracks().every(t => t.readyState === 'ended')")
        assert len(setup_calls) == 1, "A cancelled permission request must not contact the provider"

        page.locator("#tab-talk").click()
        page.evaluate("window.failHandshake = true")
        page.locator("#talk-key").fill("synthetic-for-test")
        page.locator("#talk-start").click()
        expect(page.locator("#talk-status")).to_contain_text("余额")
        assert page.evaluate("mics[2].getTracks().every(track => track.readyState === 'ended')")
        assert len(setup_calls) == 2
        # A third call reaches the review via the real button, data channel and audio cleanup.
        page.evaluate("window.failHandshake = false")
        page.locator("#talk-key").fill("synthetic-for-test")
        page.locator("#talk-start").click()
        expect(page.locator("#talk-status")).to_contain_text("正在听", timeout=20000)
        # Use the audio clock of the synthetic provider receiving RTP audio.
        # A fixed time from clicking Start can precede the first microphone packet.
        page.evaluate("""() => {
            window.receivedAudioMs = async () => {
                const stats = await answeringPeer.getStats();
                const audio = [...stats.values()].find(row =>
                    row.type === "inbound-rtp" && row.kind === "audio" && row.totalSamplesReceived > 0);
                const rate = audio && stats.get(audio.codecId)?.clockRate;
                return rate ? Math.round(audio.totalSamplesReceived * 1000 / rate) : 0;
            };
            window.waitForReceivedAudio = async milliseconds => {
                const deadline = performance.now() + 10000;
                while (performance.now() < deadline) {
                    const received = await receivedAudioMs();
                    if (received >= milliseconds) return received;
                    await new Promise(resolve => setTimeout(resolve, 25));
                }
                throw new Error("The test peer did not receive the expected microphone audio");
            };
        }""")
        page.evaluate("""async () => {
            window.coachRequest = null;
            assistantEvents.onmessage = ({data}) => {
                const message = JSON.parse(data);
                if (message.type === "response.create") window.coachRequest = message;
            };
            assistantEvents.send(JSON.stringify({
                type:"conversation.item.added", item:{role:"assistant",id:"partner-reply"}
            }));
            window.learnerStartMs = await waitForReceivedAudio(150);
            assistantEvents.send(JSON.stringify({type:"input_audio_buffer.speech_started",
                item_id:"learner-one",audio_start_ms:learnerStartMs}));
        }""")
        page.evaluate("""async () => {
            const end = await waitForReceivedAudio(learnerStartMs + 1400);
            assistantEvents.send(JSON.stringify({type:"input_audio_buffer.speech_stopped",
                item_id:"learner-one",audio_end_ms:end}));
            assistantEvents.send(JSON.stringify({type:"input_audio_buffer.committed",item_id:"learner-one"}));
        }""")
        page.locator("#talk-review").click()
        page.wait_for_function("window.coachRequest !== null")
        request = page.evaluate("coachRequest.response")
        assert request["input"] == [{"type": "item_reference", "id": "learner-one"}]
        assert request["conversation"] == "none" and request["output_modalities"] == ["text"]
        assert page.evaluate("mics[3].getTracks().every(t => t.readyState === 'ended')")
        assert page.evaluate("document.querySelector('#talk-output').muted")
        feedback = {name: {"band": 6.0, "feedback": name + " sample"} for name in
                    ("fluency", "vocabulary", "grammar", "pronunciation")}
        feedback.update(edits=[{"original": "I go yesterday", "better": "I went yesterday",
                                "why": "Use the past tense.", "anchor": {
                                    "turnId": "learner-one", "startMs": 200, "endMs": 600}}],
                        sound=None, next="Practise the past tense.")
        page.evaluate("""data => assistantEvents.send(JSON.stringify({
            type:"response.done", response:{status:"completed",metadata:coachRequest.response.metadata,
                output:[{content:[{type:"output_text",text:JSON.stringify(data)}]}]}
        }))""", feedback)
        result = page.locator("#talk-review-result")
        for expected in ("fluency sample", "vocabulary sample", "grammar sample", "pronunciation sample", "I went yesterday"):
            expect(result).to_contain_text(expected)
        expect(page.locator("#talk-status")).to_contain_text("对话已结束")
        assert page.evaluate("document.querySelector('#talk-output').srcObject === null")
        assert len(setup_calls) == 3
        page.evaluate("""answeringPeer.close(); testOscillator.stop(); audioTestContext.close();""")
        # Reopen the saved result through a fresh page, not the live review in memory.
        expect(page.locator("#talk-review-result .historyReplay")).to_be_enabled(timeout=15000)
        page.reload()
        expect(voice).to_have_value("cedar")
        expect(voice).to_be_enabled()
        expect(page.locator("#historyPicker")).to_be_visible()
        page.locator("#historySession").select_option(index=1)
        expect(page.locator("#historyReport")).to_contain_text("I went yesterday")
        with page.expect_response(lambda r: "/api/talk-history/" in r.url and r.url.endswith("/audio")) as clip:
            page.locator("#historyReport .historyReplay").click()
        payload = clip.value.request.post_data_json
        assert payload["track"] == "learner" and payload["endMs"] - payload["startMs"] == 400
        with wave.open(io.BytesIO(clip.value.body())) as wav:
            assert abs(wav.getnframes() / wav.getframerate() - .4) < .002
        assert len(setup_calls) == 3, "Listening to history must not start a provider call"
        assert not errors, errors
    finally:
        ctx.close()


if __name__ == "__main__":
    with local_server() as url, sync_playwright() as pw:
        browser = pw.chromium.launch(channel=os.environ.get("IELTS_BROWSER", "chrome"),
                                     args=["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream"])
        try:
            check(browser, url)
        finally:
            browser.close()
    print("PASS: local WebRTC audio, explicit call consent, voice events, mute, tab cleanup, late permission, retry and end-to-end four-criterion review; zero provider calls.")
