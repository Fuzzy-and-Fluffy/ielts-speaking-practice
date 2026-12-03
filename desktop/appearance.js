// GPLv3 with the WebView2 permission in licenses/WebView2-Linking-Permission.md.
(function () {
    if (window.top !== window || location.origin !== "__ORIGIN__") return;
    const launch = "__LAUNCH__", language = "__LANGUAGE__", size = "__SIZE__", voice = "__VOICE__";
    if (sessionStorage.getItem("ielts.appearanceLaunch") !== launch) {
        if (language) localStorage.setItem("ielts.lang", language);
        if (size) localStorage.setItem("ielts.size", size);
        if (voice) localStorage.setItem("ielts.voice", voice);
        const model = "__TALK_MODEL__";
        if (model) localStorage.setItem("ielts.talkModel", model);
        localStorage.setItem("ielts.examinerMode", "__EXAMINER_MODE__");
        localStorage.setItem("ielts.recordInterview", "__RECORD_INTERVIEW__");
        sessionStorage.setItem("ielts.appearanceLaunch", launch);
    }
    document.addEventListener("change", function (event) {
        const control = event.target;
        if (control.id === "language" && ["en", "zh"].includes(control.value))
            chrome.webview.postMessage("lang=" + control.value);
        if (control.id === "size" && ["90", "100", "112", "125"].includes(control.value))
            chrome.webview.postMessage("size=" + control.value);
        if (control.id === "talk-voice" && control.selectedIndex >= 0)
            chrome.webview.postMessage("voice=" + control.value);
        if (control.id === "talk-model" && ["gpt-realtime-2.1", "gpt-realtime-2.1-mini", "gpt-live-1.1"].includes(control.value))
            chrome.webview.postMessage("talkModel=" + control.value);
    });
})();
