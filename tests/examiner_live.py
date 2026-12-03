"""Run one simulated, full-duplex examiner with real local WebRTC and a fake microphone."""
from copy import deepcopy
import json
import os
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

from examiner_readaloud import BANK
from seasonal_bank import local_server


ANSWER = """async sdp => {
    const peer = new RTCPeerConnection();
    window.remotePeer = peer;
    peer.ondatachannel = ({channel}) => {
        window.control = channel;
        window.emit = event => channel.send(JSON.stringify(event));
        channel.onmessage = ({data}) => {
            const event = JSON.parse(data);
            if (event.type === 'conversation.item.create') (window.extraItems ??= []).push(event.item);
            if (event.type !== 'response.create') return;
            const metadata = event.response.metadata;
            if (metadata?.answerIntent) {
                const request = event.response;
                const ids = request.input.filter(item => item.type === 'item_reference').map(item => item.id);
                // These are the fixture model's labelled results for the synthetic audio items.
                const intent = ids.length === 1 ? candidateUtterances[ids[0]]?.intent : 'ANSWER';
                const id = 'intent-' + intents.length;
                intents.push(request);
                if (intent === "REJECT_CHECK") {
                    emit({type:'error', error:{type:'rate_limit_error', code:'rate_limit_exceeded', event_id:event.event_id}});
                    return;
                }
                emit({type:'response.created', response:{id, metadata}});
                emit({type:'response.done', response:{id, metadata, status:'completed',
                    output:[{type:'message', role:'assistant',
                        content:[{type:'output_text', text: intent || 'ANSWER'}]}]}});
                return;
            }
            const id = 'fake-response-' + responses.length;
            responses.push({id, request:event.response});
            emit({type:'response.created', response:{id, metadata}});
            emit({type:'output_audio_buffer.started', response_id:id});
        };
    };
    await peer.setRemoteDescription({type:'offer', sdp});
    const audio = new AudioContext();
    const output = audio.createMediaStreamDestination();
    const gain = audio.createGain();
    gain.gain.value = .001;
    const oscillator = audio.createOscillator();
    oscillator.connect(gain).connect(output);
    oscillator.start();
    peer.addTrack(output.stream.getAudioTracks()[0], output.stream);
    await peer.setLocalDescription(await peer.createAnswer());
    if (peer.iceGatheringState !== 'complete') await new Promise(resolve => {
        peer.onicegatheringstatechange = () => {
            if (peer.iceGatheringState === 'complete') resolve();
        };
    });
    return peer.localDescription.sdp;
}"""


def check(browser, url):
    bank = deepcopy(BANK)
    bank["cards"][0]["discussion"].extend([
        "What makes a journey memorable?",
        "How could better bus services change the way people travel?",
    ])
    ctx = browser.new_context(locale="en-US", permissions=["microphone"])
    page = ctx.new_page()
    handshakes, forbidden = [], []
    page.add_init_script("""{
        window.responses = []; window.intents = []; window.mics = []; window.candidateUtterances = {};
        // Drive real RTP with a controllable synthetic microphone, including speech
        // that starts before the simulated server reports its next VAD event.
        navigator.mediaDevices.getUserMedia = async () => {
            const audio = new AudioContext();
            const output = audio.createMediaStreamDestination();
            const tone = audio.createOscillator();
            const gain = audio.createGain();
            gain.gain.value = 0;
            tone.connect(gain).connect(output);
            tone.start();
            await audio.resume();
            window.speakAt = level => { gain.gain.value = level; };
            const track = output.stream.getAudioTracks()[0];
            const stop = track.stop.bind(track);
            track.stop = () => { stop(); tone.stop(); void audio.close(); };
            mics.push(output.stream);
            return output.stream;
        };
        window.listening = () => mics.some(s => s.getAudioTracks().some(t => t.enabled && t.readyState === 'live'));
    }""")

    def route_request(route):
        req = route.request
        path = urlsplit(req.url).path
        if not req.url.startswith(url):
            forbidden.append(path)
            route.abort()
        elif path == "/studio-bank.js":
            route.fulfill(content_type="text/javascript", body="const BANK = " + json.dumps(bank) + ";")
        elif path == "/api/practice-history":
            data = req.post_data_json
            assert req.method == "POST" and (data == {} or set(data) == {"part", "text"})
            route.fulfill(json={"ok": True} if data else {"ok": True, "items": []})
        elif path == "/api/scoring/key-status":
            route.fulfill(json={"ok": True, "saved": False, "supported": False})
        elif path == "/api/scoring/sessions":
            route.fulfill(json={"ok": True, "sessions": [], "skipped": 0})
        elif path == "/api/voice/session":
            p = req.post_data_json
            assert p["mode"] == "live_examiner" and p["consent"] is True
            assert p["apiKey"] == "fixture-key"
            audio = p["sdp"].split("m=audio ", 1)[1].split("\nm=", 1)[0]
            assert "a=sendrecv" in audio
            handshakes.append(p["voice"])
            route.fulfill(json={"ok":True, "sdp":page.evaluate(ANSWER, p["sdp"]), "model":"local-test"})
        elif req.method == "POST" and path not in {
                "/api/scoring/folder-status", "/api/talk-history/sessions"}:
            forbidden.append(path)
            route.abort()
        else:
            route.continue_()

    ctx.route("**/*", route_request)
    page.on("dialog", lambda d: d.accept())
    counter = 0

    def next_response(timeout=12000):
        nonlocal counter
        page.wait_for_function("n => responses.length === n + 1", arg=counter, timeout=timeout)
        request = page.evaluate("n => responses[n].request", counter)
        assert "examinerTurn" in request["metadata"]
        assert page.evaluate("!listening()"), "Mute the candidate's uplink during examiner speech"
        counter += 1
        return request

    def finish_audio():
        page.evaluate("""() => {
            const {id, request} = responses.at(-1);
            const response = {id, status:'completed', metadata:request.metadata, output:[]};
            emit({type:'response.done', response});
            emit({type:'output_audio_buffer.stopped', response_id:id});
        }""")

    def event(kind, item):
        page.evaluate("([type, item_id]) => emit({type, item_id})", ["input_audio_buffer." + kind, item])

    def answer(item, already_speaking=False, words="I enjoy it, especially when I travel with friends.", intent="ANSWER"):
        page.wait_for_function("listening()")
        page.evaluate("([item, words, intent]) => { candidateUtterances[item] = {words, intent}; }", [item, words, intent])
        if not already_speaking:
            event("speech_started", item)
        page.evaluate("speakAt(0)")
        event("speech_stopped", item)
        event("committed", item)

    def expect_unseen(text):
        expect(page.get_by_text(text, exact=False).filter(visible=True)).to_have_count(0)

    def request_repeat(item, words, question):
        page.wait_for_function("listening()")
        # A partly spent section must retain its time even on the last question.
        page.evaluate("deadline -= 5000")
        before = page.evaluate("({stage, q, remaining: sectionBalance(), paper: paperText()})")
        before_voice = list(handshakes)
        answer(item, words=words, intent="REPEAT")
        reply = next_response()
        assert reply["input"][0]["content"][0]["text"] == "Of course. " + question, "Replay the exact active question"
        assert page.evaluate("({stage,q})") == {"stage": before["stage"], "q": before["q"]}
        expect_unseen(question)
        finish_audio()
        page.wait_for_function("listening()")
        assert before["remaining"] - 12000 <= page.evaluate("sectionBalance()") <= before["remaining"] + 250
        assert page.evaluate("paperText()") == before["paper"]
        assert handshakes == before_voice, "Stay with the same examiner voice and session"

    def expire_timer():
        page.evaluate("deadline = performance.now() - 50; clockUpdate(); clockUpdate()")

    try:
        page.goto(url + "#mock")
        page.locator("#language").select_option("en")
        live = page.locator("#examiner-live-toggle")
        expect(live).not_to_be_checked()
        expect(page.locator("#mock-record-toggle")).not_to_be_checked()
        live.check()
        expect(page.locator("#examiner-voice-toggle")).to_be_checked()
        expect(page.locator("#examiner-live-notice")).to_contain_text("OpenAI")
        page.locator("#mock-once-key").fill("fixture-key")
        assert not handshakes and page.evaluate("mics.length === 0")
        page.locator("#toggle").click()
        opening = next_response()
        assert "full name" in opening["input"][0]["content"][0]["text"].lower()
        assert len(handshakes) == 1 and handshakes[0] in page.locator("#examiner-voice-name").inner_text().lower()
        finish_audio()
        page.evaluate("speakAt(.25)")
        page.wait_for_function("""async () => {
            if (!listening()) return false;
            const stats = await remotePeer.getStats();
            return [...stats.values()].some(row => row.type === 'inbound-rtp' &&
                row.kind === 'audio' && row.bytesReceived > 0 && row.totalAudioEnergy > 0);
        }""", timeout=10000)
        answer("intro")
        for i in range(len(bank["part1"])):
            next_response()
            assert page.evaluate("stage") == 1
            selected = page.evaluate("paper.questions[q].text")
            expect_unseen(selected)
            sent = page.evaluate("responses.at(-1).request")
            assert selected in sent["input"][0]["content"][0]["text"]
            assert selected not in sent["instructions"]
            finish_audio()
            page.wait_for_function("listening()")
            if i == len(bank["part1"]) - 1:
                request_repeat("part1-pardon", "I beg your pardon?", selected)
            page.evaluate("speakAt(.25)")
            if i == 0:
                # The provider misses the start even though audio reaches the remote peer.
                page.wait_for_timeout(12500)
                assert page.evaluate("stage === 1 && q === 0 && listening()"), "Initial silence timer cut active speech"
            event("speech_started", f"part1-{i}")
            page.evaluate("deadline -= 31_000; clockUpdate()")
            assert page.evaluate("stage === 1 && responses.length === " + str(counter))
            if i == 0:
                event("committed", "not-the-active-speech")
                page.wait_for_timeout(150)
                assert page.evaluate("responses.length") == counter
            answer(f"part1-{i}", already_speaking=True,
                   words="I once said 'I beg your pardon?' when I lost my way. The driver helped me.")
            if i == 0:
                # After the candidate stops, a running fan can remain audible.
                page.evaluate("speakAt(.014)")
            if i == 1:
                page.wait_for_timeout(1700)
                page.evaluate("speakAt(.25)")
                page.wait_for_timeout(1400)
                assert page.evaluate("stage === 1 && q === 1 && listening()"), "Turn grace cut resumed speech"
                answer("continued-answer")

        next_response()
        assert page.evaluate("stage") == 2
        finish_audio()
        page.wait_for_function("stage === 3 && deadline !== null")
        assert page.evaluate("sectionBalance() > 58500 && !listening()")
        card = bank["cards"][0]
        for line in [card["prompt"], *card["bullets"]]:
            expect(page.get_by_text(line, exact=True).filter(visible=True)).to_have_count(1)
        expire_timer()
        next_response()
        assert page.evaluate("stage === 4 && deadline === null && Math.ceil(remaining / 1000) === 120")
        finish_audio()
        page.wait_for_function("stage === 4 && deadline !== null")
        assert page.evaluate("sectionBalance() > 118000")
        answer("pause-in-the-long-turn", words="Give me a moment to remember what happened next.", intent="CONTINUE")
        page.wait_for_function("intents.some(r => r.input.some(i => i.id === 'pause-in-the-long-turn'))")
        assert page.evaluate("stage === 4 && responses.length === " + str(counter))
        page.evaluate("deadline -= 65000")
        answer("end-of-long-turn", words="That was why the trip meant so much to me.", intent="COMPLETE")
        next_response()
        assert page.evaluate("stage") == 5
        finish_audio()

        first_question = next_response()
        selected, final_question, next_question = card["discussion"]
        assert page.evaluate("stage === 6 && q === 0")
        assert first_question["input"][0]["content"][0]["text"].endswith(selected)
        expect_unseen(selected)
        finish_audio()
        answer("part3-first-answer", words="I enjoy taking local buses because I meet more people that way.", intent="ANSWER 2")
        follow = next_response()
        assert page.evaluate("stage === 6 && q === 1")
        assert follow["input"][0]["content"][0]["text"] == next_question, "Ask the related selection verbatim from the bank"
        expect_unseen(next_question)
        finish_audio()
        request_repeat("part3-repeat", "Can you repeat the question, please?", next_question)
        request_repeat("part3-repeat-again", "Sorry, could you say that again?", next_question)
        answer("part3-second-answer")
        last = next_response()
        assert page.evaluate("stage === 6 && q === 2")
        assert last["input"][0]["content"][0]["text"] == final_question
        expect_unseen(final_question)
        finish_audio()
        page.wait_for_function("listening()")
        event("speech_started", "last-answer")
        expire_timer()
        assert page.evaluate("stage === 6 && responses.length === " + str(counter))
        answer("last-answer", already_speaking=True)
        next_response()
        assert page.evaluate("stage") == 7
        finish_audio()
        page.wait_for_function("finished && mics.every(s => s.getTracks().every(t => t.readyState==='ended'))")
        assert len(handshakes) == 1
        assert not page.evaluate("window.extraItems?.length"), "The examiner should not add prompts for invented follow-ups"
        expected_items = page.evaluate("Object.keys(candidateUtterances)")
        seen = []
        for request in page.evaluate("intents"):
            assert request["output_modalities"] == ["text"] and request["conversation"] == "none"
            ids = [item["id"] for item in request["input"] if item["type"] == "item_reference"]
            assert ids, "Classify the actual candidate audio in this turn"
            if ids == ["part3-first-answer"]:
                choices = [item for item in request["input"] if item["type"] == "message"]
                assert len(choices) == 1, "The model needs a choice between the two remaining bank questions"
                choice_text = choices[0]["content"][0]["text"]
                assert final_question in choice_text and next_question in choice_text
                assert selected not in choice_text
            else:
                assert len(ids) == len(request["input"]), "Choice input only belongs on a bank-selection turn"
            seen.extend(ids)
        assert sorted(seen) == sorted(expected_items), "Classify only this answer's committed audio, once"
        official_paper = page.evaluate("paperText()")
        part3_lines = official_paper.split("\nPart 3\n", 1)[1].partition("\n\n")[0].splitlines()
        assert part3_lines == [f"{n}. {question}" for n, question in enumerate([selected, next_question, final_question], 1)]

        for leave in ("tab", "switch"):
            page.locator("#generate").click()
            expect(live).to_be_checked()
            page.locator("#mock-once-key").fill("fixture-key")
            page.locator("#toggle").click()
            next_response()
            if leave == "tab":
                finish_audio()
                page.wait_for_function("listening()")
                toggle = page.locator("#toggle")
                toggle.click()
                page.wait_for_function("""control.readyState === 'closed' && deadline === null &&
                    mics.every(s => s.getTracks().every(track => track.readyState === 'ended'))""")
                expect(page.locator("#aiArea")).to_be_hidden()
                repeat = page.locator("#examiner-repeat")
                expect(repeat).to_be_disabled()
                mic_count = page.evaluate("mics.length")
                repeat.evaluate("button => button.click()")
                page.wait_for_timeout(350)
                assert len(handshakes) == 2 and page.evaluate("mics.length") == mic_count
                assert page.evaluate("deadline === null && !listening()")
                toggle.click()  # Explicit Resume reopens this examiner, with the same voice.
                next_response()
                assert len(handshakes) == 3 and handshakes[-1] == handshakes[-2]
                assert page.evaluate("mics.length") == mic_count + 1
                finish_audio()
                page.wait_for_function("listening()")
                # Let the unanswered opening time out. It has no speech item to classify.
                prior_decisions = page.evaluate("intents.length")
                next_response(timeout=16000)
                assert page.evaluate("stage") == 1 and page.evaluate("intents.length") == prior_decisions
                page.locator("#tab-library").click()
            else:
                live.uncheck()
            page.wait_for_function("control.readyState === 'closed' && mics.every(s => s.getTracks().every(t => t.readyState==='ended'))")
        assert len(handshakes) == 4 and not forbidden, forbidden
        # Exercise the two-minute limit separately from semantic early completion.
        page.locator("#generate").click()
        live.check()
        page.locator("#mock-once-key").fill("fixture-key")
        page.locator("#toggle").click()
        for stage in range(4):
            page.wait_for_function("s => stage === s", arg=stage)
            if stage != 3:
                next_response()
                finish_audio()
            if stage < 2:
                page.wait_for_function("listening()")
                page.locator("#advance").click()
            elif stage == 3:
                expire_timer()
        next_response()
        finish_audio()
        page.wait_for_function("stage === 4 && listening()")
        page.evaluate("deadline -= 75000")
        answer("declined-pause-check", intent="REJECT_CHECK")
        page.wait_for_function("intents.some(r => r.input.some(i => i.id === 'declined-pause-check'))")
        assert page.evaluate("stage === 4 && deadline !== null && listening()")
        expire_timer()
        next_response()
        assert page.evaluate("stage") == 5
    finally:
        ctx.close()


if __name__ == "__main__":
    with local_server() as url, sync_playwright() as pw:
        browser = pw.chromium.launch(channel=os.environ.get("IELTS_BROWSER", "chrome"),
                                     args=["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"])
        try:
            check(browser, url)
        finally:
            browser.close()
    print("PASS: one live examiner, semantic answer boundaries, quiet prep, uninterrupted long turn, oral repeats, bank-only follow-ups, timed pivot and mic release.")
