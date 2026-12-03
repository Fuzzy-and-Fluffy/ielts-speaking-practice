// GPLv3 with the WebView2 permission in licenses/WebView2-Linking-Permission.md.
using System;
using System.IO;
using System.Reflection;

// Restore only supported user preferences when a new desktop session gets a different origin.
public sealed class DesktopPreferences
{
    private readonly string file;
    private string language = "", size = "", voice = "", talkModel = "";
    private string examinerMode = "off", recordInterview = "off";
    public string Microphone { get; private set; }

    public DesktopPreferences(string directory)
    {
        Microphone = "ask";
        file = Path.Combine(directory, "appearance.txt");
        if (!File.Exists(file)) return;
        foreach (var line in File.ReadAllLines(file)) Apply(line);
    }

    private bool Apply(string choice)
    {
        switch (choice)
        {
            case "lang=en": case "lang=zh":
                language = choice.Substring(5);
                return true;
            case "size=90": case "size=100": case "size=112": case "size=125":
                size = choice.Substring(5);
                return true;
            case "voice=alloy": case "voice=ash": case "voice=ballad": case "voice=coral": case "voice=echo":
            case "voice=sage": case "voice=shimmer": case "voice=verse": case "voice=marin": case "voice=cedar":
                voice = choice.Substring(6);
                return true;
            case "talkModel=gpt-realtime-2.1": case "talkModel=gpt-realtime-2.1-mini": case "talkModel=gpt-live-1.1":
                talkModel = choice.Substring("talkModel=".Length);
                return true;
            case "examinerMode=off": case "examinerMode=read": case "examinerMode=live":
                examinerMode = choice.Substring("examinerMode=".Length);
                return true;
            case "recordInterview=off": case "recordInterview=on":
                recordInterview = choice.Substring("recordInterview=".Length);
                return true;
            case "microphone=ask": case "microphone=allow": case "microphone=deny":
                Microphone = choice.Substring("microphone=".Length);
                return true;
            default:
                return false;
        }
    }

    public void Save(string choice)
    {
        if (!Apply(choice)) return;
        Directory.CreateDirectory(Path.GetDirectoryName(file));
        var temporary = file + ".new";
        try
        {
            File.WriteAllLines(temporary, new[] { "lang=" + language, "size=" + size, "voice=" + voice,
                "talkModel=" + talkModel, "examinerMode=" + examinerMode, "recordInterview=" + recordInterview, "microphone=" + Microphone });
            if (File.Exists(file)) File.Replace(temporary, file, null);
            else File.Move(temporary, file);
        }
        finally { if (File.Exists(temporary)) File.Delete(temporary); }
    }

    public string StartupScript(Uri origin)
    {
        if (origin.Host != "localhost" || origin.Scheme != "http") throw new ArgumentException("Expected loopback origin.");
        // A fresh window always starts from disk even when Windows reuses an old port.
        // A subsequent reload keeps the user's most recent choice for this window.
        using (var stream = Assembly.GetExecutingAssembly().GetManifestResourceStream("Appearance.js"))
        using (var reader = new StreamReader(stream))
            return reader.ReadToEnd().Replace("__ORIGIN__", origin.GetLeftPart(UriPartial.Authority))
                .Replace("__LAUNCH__", Guid.NewGuid().ToString("N"))
                .Replace("__LANGUAGE__", language).Replace("__SIZE__", size).Replace("__VOICE__", voice)
                .Replace("__TALK_MODEL__", talkModel).Replace("__EXAMINER_MODE__", examinerMode).Replace("__RECORD_INTERVIEW__", recordInterview);
    }
}
