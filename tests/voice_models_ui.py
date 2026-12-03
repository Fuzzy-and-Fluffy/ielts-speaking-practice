"""Three conversation choices, recorded locally with a synthetic microphone and loopback RTC."""
import os

from playwright.sync_api import expect, sync_playwright
from seasonal_bank import local_server


def exercise(browser, url):
    context = browser.new_context(locale="en-US", permissions=["microphone"])
    page = context.new_page()
    failures = []
    page.on("pageerror", lambda e: failures.append(str(e)))
    context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(url) else route.abort())
    context.route("**/api/scoring/key-status", lambda r: r.fulfill(json={"ok": True, "saved": False, "supported": False}))
    starts, persisted, reviews = [], [], []
    page.add_init_script("""window.testPeers = [];
        window.mics = [];
        const gum = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
        navigator.mediaDevices.getUserMedia = async data => {
            const stream = await gum(data); mics.push(stream); return stream;
        };""")

    def answer(route):
        body = route.request.post_data_json
        assert body["mode"] == "conversation" and body["consent"] and body["apiKey"] == "fixture-only"
        assert body["voice"] == "cedar"
        starts.append(body["model"])
        if body["model"] == "gpt-live-1.1":
            assert "a=candidate:" in body["sdp"]
        sdp = page.evaluate("""async ({model,sdp}) => {
            const peer = new RTCPeerConnection();
            const state = window.remote = {peer, commands:[], model}; testPeers.push(state);
            peer.ondatachannel = ({channel}) => {
                state.channel=channel;
                state.send=(type,extra={}) => channel.send(JSON.stringify({type,...extra}));
                channel.onmessage = ({data}) => {
                    const cmd=JSON.parse(data); state.commands.push(cmd);
                    if (cmd.type==="session.close" && !window.omitClose) state.send("session.closed",{session:{id:"live_fixture"}});
                };
            };
            await peer.setRemoteDescription({type:"offer",sdp});
            const audio = state.audio = new AudioContext();
            const output = audio.createMediaStreamDestination();
            const osc = state.osc = audio.createOscillator(); osc.connect(output); osc.start();
            peer.addTrack(output.stream.getAudioTracks()[0],output.stream);
            await peer.setLocalDescription(await peer.createAnswer());
            if (peer.iceGatheringState!=="complete") await new Promise(resolve => {
                peer.onicegatheringstatechange=()=>{ if (peer.iceGatheringState==="complete") resolve(); };
            });
            return peer.localDescription.sdp;
        }""", {"model": body["model"], "sdp": body["sdp"]})
        data = {"ok": True, "sdp": sdp, "model": body["model"]}
        if body["model"] == "gpt-live-1.1":
            data["sessionId"] = "live_fixture"
        route.fulfill(json=data)

    def finish(route):
        rsp = route.fetch()
        assert rsp.ok, rsp.status
        persisted.append(route.request.url.split("/")[-2])
        route.fulfill(response=rsp)

    def assess(route):
        sid = route.request.url.split("/")[-2]
        assert sid in persisted and route.request.post_data_json == {"consent": True, "language": "en", "apiKey": "fixture-only"}
        assert page.evaluate("remote.commands.filter(m=>m.type==='session.close').length") == 1
        reviews.append(sid)
        feedback = {key: {"band": None, "feedback": "A short sample."} for key in ("fluency", "vocabulary", "grammar", "pronunciation")}
        feedback.update(edits=[], sound=None, next="Develop a reason.")
        route.fulfill(json={"ok": True, "review": {"count": 1, "basis": "learner-recording", "data": feedback}})

    context.route("**/api/voice/session", answer)
    context.route("**/api/talk-history/*/finish", finish)
    context.route("**/api/talk-history/*/assess", assess)
    try:
        page.goto(url+"#talk")
        page.locator("#tab-talk").click()
        expect(page.locator("#language")).to_have_value("zh")
        expect(page.locator("html")).to_have_attribute("lang", "zh")
        expect(page.locator("#talk-model")).to_have_value("gpt-live-1.1")
        page.locator("#language").select_option("en")
        model = page.get_by_role("combobox", name="Conversation model")
        expect(model).to_have_value("gpt-live-1.1")
        for index, selected in enumerate(("gpt-live-1.1", "gpt-realtime-2.1", "gpt-realtime-2.1-mini", "gpt-live-1.1")):
            if index:
                model.select_option(selected)
            page.locator("#talk-voice").select_option("cedar")
            page.reload()
            expect(page.locator("#language")).to_have_value("en")
            expect(model).to_have_value(selected)
            expect(page.locator("#talk-voice")).to_have_value("cedar")
            page.locator("#talk-key").fill("fixture-only")
            page.locator("#talk-start").click()
            page.wait_for_function("window.remote?.channel?.readyState==='open'")
            expect(model).to_be_disabled()
            if selected != "gpt-live-1.1":
                page.wait_for_function("remote.commands.some(m=>m.type==='response.create')")
                page.evaluate("for (let n=0;n<2;n++) remote.send('session.created')")
                expect(page.locator("#talk-mute")).to_be_visible()
                commands = page.evaluate("remote.commands")
                assert len(commands) == 1 and commands[0]["response"]["output_modalities"] == ["audio"]
                assert "instructions" not in commands[0]["response"]  # inherit the session greeting
                expect(page.locator("#talk-review")).to_be_disabled()
                page.locator("#talk-end").click()
            else:
                expect(page.locator("#talk-mute")).to_be_hidden()
                page.evaluate("remote.send('session.started',{session:{id:'some_other_session'}})")
                expect(page.locator("#talk-mute")).to_be_hidden()
                page.evaluate("for(let n=0;n<2;n++)remote.send('session.started',{session:{id:'live_fixture'}})")
                expect(page.locator("#talk-status")).to_contain_text("both speak")
                assert page.evaluate("remote.commands.length") == 0
                expect(page.locator("#talk-review")).to_be_disabled()
                page.evaluate("remote.send('session.output_transcript.delta',{delta:'Hello!'})")
                expect(page.locator("#talk-review")).to_be_disabled()
                page.locator("#talk-mute").click()
                assert not page.evaluate("mics.at(-1).getAudioTracks()[0].enabled")
                page.locator("#talk-mute").click()
                page.evaluate("remote.send('session.input_transcript.delta',{delta:'An idea.'})")
                expect(page.locator("#talk-review")).to_be_enabled()
                def cancel(dialog):
                    assert "microphone recording" in dialog.message and "GPT-Audio-1.5" in dialog.message
                    dialog.dismiss()
                page.once("dialog", cancel)
                page.locator("#talk-review").click()
                assert not page.evaluate("remote.commands.length") and len(reviews) == (0 if index == 0 else 1)
                if index == 0:
                    page.once("dialog", lambda dialog: dialog.accept())
                    page.locator("#talk-review").click()
                    expect(page.locator("#talk-review-result")).to_contain_text("your microphone recording")
                    assert len(reviews) == 1
                else:
                    page.evaluate("window.omitClose=true")
                    page.locator("#talk-end").click()
                    expect(page.locator("#talk-status")).to_contain_text("did not confirm", timeout=8000)
                    assert len(reviews) == 1
                assert page.evaluate("remote.commands.map(c=>c.type)") == ["session.close"]
            expect(model).to_be_enabled()
            page.wait_for_function("Talk.closeState() === 'idle'", timeout=10000)
            assert len(persisted) == index + 1, (selected, persisted)
            assert page.evaluate("mics.at(-1).getTracks().every(t=>t.readyState==='ended')")
            page.evaluate("remote.peer.close(); remote.osc.stop(); remote.audio.close()")
        assert starts == ["gpt-live-1.1","gpt-realtime-2.1","gpt-realtime-2.1-mini","gpt-live-1.1"]
        assert len(persisted)==4 and not failures, (len(persisted), failures)
    finally:
        context.close()


if __name__ == "__main__":
    with local_server() as url, sync_playwright() as pw:
        browser = pw.chromium.launch(channel=os.environ.get("IELTS_BROWSER","chrome"),
                                     args=["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream"])
        try:
            exercise(browser,url)
        finally:
            browser.close()
    print("PASS: three models, remembered selections, opening lifecycle, graceful/uncertain close, reviewed saved audio, zero provider calls.")
