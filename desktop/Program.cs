// GPLv3 with the WebView2 permission in licenses/WebView2-Linking-Permission.md.
using System;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Threading;
using System.Threading.Tasks;
using System.Text;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;
using System.Reflection;

[assembly: AssemblyTitle("IELTS Speaking Practice")]
[assembly: AssemblyProduct("IELTS Speaking Practice")]
[assembly: AssemblyDescription("Local speaking examiner")]

internal static class Program
{
    [DllImport("shell32.dll", CharSet = CharSet.Unicode)]
    private static extern int SetCurrentProcessExplicitAppUserModelID(string appId);
    [DllImport("user32.dll")]
    private static extern bool SetForegroundWindow(IntPtr window);
    [DllImport("user32.dll")]
    private static extern bool ShowWindowAsync(IntPtr window, int command);

    [STAThread]
    private static void Main()
    {
        string localData = Environment.GetEnvironmentVariable("LOCALAPPDATA") ??
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        string profile = Path.GetFullPath(Path.Combine(localData, "IELTS Speaking Workbench")).ToUpperInvariant();
        string instance;
        using (var hash = SHA256.Create())
            instance = @"Local\WonderingWorks.Speaking.Desktop." +
                BitConverter.ToString(hash.ComputeHash(Encoding.UTF8.GetBytes(profile))).Replace("-", "");
        bool owner;
        using (var activate = new EventWaitHandle(false, EventResetMode.AutoReset, instance + ".Activate"))
        using (var mutex = new Mutex(true, instance, out owner))
        {
            if (!owner)
            {
                activate.Set();
                return;
            }
            SetCurrentProcessExplicitAppUserModelID("WonderingWorks.Speaking.Examiner");
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            using (var window = new ExaminerWindow())
            {
                var handle = window.Handle;
                var wake = ThreadPool.RegisterWaitForSingleObject(activate, (state, timedOut) => {
                    if (!window.IsDisposed)
                    {
                        ShowWindowAsync(handle, 9);
                        SetForegroundWindow(handle);
                    }
                }, null, Timeout.Infinite, false);
                try { Application.Run(window); }
                finally { wake.Unregister(null); }
            }
        }
    }
}

internal sealed class ExaminerWindow : Form
{
    private readonly WebView2 view = new WebView2();
    private readonly string appDir = AppDomain.CurrentDomain.BaseDirectory;
    private Process service;
    private ProcessJob job;
    private Uri origin;
    private bool closing;

    internal ExaminerWindow()
    {
        Text = "IELTS Speaking Practice · 雅思口语练习";
        Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath);
        ClientSize = new Size(1100, 780);
        MinimumSize = new Size(480, 480);
        StartPosition = FormStartPosition.CenterScreen;
        view.Dock = DockStyle.Fill;
        Controls.Add(view);
        Shown += Start;
        FormClosing += CloseRequested;
    }

    private async void Start(object sender, EventArgs args)
    {
        try
        {
            // The copied update helper must outlive the window's service job.
            var preflight = new ProcessStartInfo(Path.Combine(appDir, "runtime", "python.exe"),
                "-B -X utf8 open_workbench.py --native-preflight " + Process.GetCurrentProcess().Id);
            preflight.WorkingDirectory = appDir;
            preflight.UseShellExecute = false;
            preflight.CreateNoWindow = true;
            using (var checker = Process.Start(preflight))
            {
                await Task.Run(() => checker.WaitForExit());
                if (closing || IsDisposed) return;
                if (checker.ExitCode == 20) { closing = true; Close(); return; }
                if (checker.ExitCode == 21)
                    MessageBox.Show(this, "新版安装条款已变更。请从官方发布页下载安装包，阅读并确认新版条款。\nThe update has new terms. Use the official installer to review them.", Text);
                else if (checker.ExitCode != 0)
                    throw new IOException("无法检查本机启动状态。请重新打开或修复安装。");
            }
            CoreWebView2Environment.GetAvailableBrowserVersionString();
            var tokenBytes = new byte[32];
            using (var rng = RandomNumberGenerator.Create()) rng.GetBytes(tokenBytes);
            string token = BitConverter.ToString(tokenBytes).Replace("-", "");
            var start = new ProcessStartInfo(Path.Combine(appDir, "runtime", "python.exe"),
                "-B -u -X utf8 open_workbench.py --native-service");
            start.WorkingDirectory = appDir;
            start.UseShellExecute = false;
            start.CreateNoWindow = true;
            start.RedirectStandardOutput = true;
            start.EnvironmentVariables["IELTS_DESKTOP_TOKEN"] = token;
            job = new ProcessJob();
            service = Process.Start(start);
            job.Attach(service);
            Task<string> output = service.StandardOutput.ReadLineAsync();
            if (await Task.WhenAny(output, Task.Delay(20000)) != output)
                throw new IOException("本机服务未能及时启动。请关闭工作台并重试。");
            string address = await output;
            if (!Uri.TryCreate(address, UriKind.Absolute, out origin) || !origin.IsLoopback ||
                origin.Host != "localhost" || origin.Scheme != "http" || origin.Port <= 0)
                throw new IOException("本机服务未返回有效地址。请重新安装工作台。");
            string localData = Environment.GetEnvironmentVariable("LOCALAPPDATA") ??
                Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            string profile = Path.Combine(localData, "IELTS Speaking Workbench", "DesktopBrowser");
            var env = await CoreWebView2Environment.CreateAsync(null, profile);
            await view.EnsureCoreWebView2Async(env);
            var core = view.CoreWebView2;
            var preferences = new DesktopPreferences(Path.Combine(localData, "IELTS Speaking Workbench"));
            await core.AddScriptToExecuteOnDocumentCreatedAsync(preferences.StartupScript(origin));
            core.WebMessageReceived += (o, e) => {
                if (!IsLocal(e.Source)) return;
                string message;
                try { message = e.TryGetWebMessageAsString(); }
                catch (ArgumentException) { return; }
                if (message == "choose-recording-folder")
                {
                    using (var picker = new FolderBrowserDialog())
                    {
                        picker.Description = "选择模考录音保存文件夹 / Choose a mock interview recording folder";
                        if (picker.ShowDialog(this) == DialogResult.OK)
                            core.PostWebMessageAsString("recording-folder=" + picker.SelectedPath);
                    }
                    return;
                }
                if (message == "microphone-allow-if-unset")
                    message = preferences.Microphone == "ask" ? "microphone=allow" : "microphone-status";
                if (message == "microphone-status") {
                    core.PostWebMessageAsString("microphone=" + preferences.Microphone);
                    return;
                }
                try {
                    preferences.Save(message);
                    if (message.StartsWith("microphone=", StringComparison.Ordinal))
                        core.PostWebMessageAsString("microphone=" + preferences.Microphone);
                }
                catch (IOException) { MessageBox.Show(this, "未能保存工作台设置。请检查本机磁盘空间。", Text); }
                catch (UnauthorizedAccessException) { MessageBox.Show(this, "未能保存工作台设置。请检查本机应用数据文件夹权限。", Text); }
            };
            core.Settings.AreDevToolsEnabled = false;
            core.Settings.AreDefaultContextMenusEnabled = false;
            core.Settings.IsStatusBarEnabled = false;
            core.Settings.IsPasswordAutosaveEnabled = false;
            core.Settings.IsGeneralAutofillEnabled = false;
            core.AddWebResourceRequestedFilter(origin.GetLeftPart(UriPartial.Authority) + "/*", CoreWebView2WebResourceContext.All);
            core.WebResourceRequested += (o, e) => {
                if (IsLocal(e.Request.Uri)) e.Request.Headers.SetHeader("X-IELTS-Desktop", token);
            };
            core.NavigationStarting += (o, e) => {
                if (IsLocal(e.Uri)) return;
                e.Cancel = true;
                if (e.IsUserInitiated) OpenInfo(e.Uri);
            };
            core.NewWindowRequested += (o, e) => {
                e.Handled = true;
                if (e.IsUserInitiated) OpenInfo(e.Uri);
            };
            Task pendingMicChoice = null;
            core.PermissionRequested += async (o, e) => {
                bool mic = IsLocal(e.Uri) && e.PermissionKind == CoreWebView2PermissionKind.Microphone;
                e.SavesInProfile = false;
                e.State = CoreWebView2PermissionState.Deny;
                if (!mic) return;
                if (preferences.Microphone == "ask") {
                    using (e.GetDeferral()) {
                        if (pendingMicChoice == null || pendingMicChoice.IsCompleted)
                            pendingMicChoice = AskMicrophone(preferences);
                        await pendingMicChoice;
                        if (closing || view.IsDisposed) return;
                        core.PostWebMessageAsString("microphone=" + preferences.Microphone);
                        if (preferences.Microphone == "allow") e.State = CoreWebView2PermissionState.Allow;
                    }
                } else if (preferences.Microphone == "allow") e.State = CoreWebView2PermissionState.Allow;
            };
            core.Navigate(origin.AbsoluteUri);
        }
        catch (WebView2RuntimeNotFoundException)
        {
            if (MessageBox.Show(this, "此电脑需要 Microsoft Edge WebView2 Runtime。打开微软下载页，安装 Evergreen Runtime 后再启动工作台？",
                Text, MessageBoxButtons.YesNo, MessageBoxIcon.Information) == DialogResult.Yes)
                Process.Start("https://developer.microsoft.com/microsoft-edge/webview2/");
            closing = true;
            Close();
        }
        catch (Exception ex)
        {
            if (!IsDisposed)
            {
                MessageBox.Show(this, "工作台未能启动。请重新打开或修复安装。\n" + ex.Message, Text,
                    MessageBoxButtons.OK, MessageBoxIcon.Error);
                closing = true;
                Close();
            }
        }
    }

    private async Task AskMicrophone(DesktopPreferences preferences)
    {
        // Leave the WebView permission callback before displaying a modal Windows dialog.
        await Task.Yield();
        if (preferences.Microphone == "ask") {
            var answer = MessageBox.Show(this, "是否允许雅思口语工作台在练习时使用麦克风？工作台会记住你的选择，可在设置中更改。",
                Text, MessageBoxButtons.YesNo, MessageBoxIcon.Question);
            try { preferences.Save(answer == DialogResult.Yes ? "microphone=allow" : "microphone=deny"); }
            catch (IOException) { MessageBox.Show(this, "未能保存麦克风设置。请检查本机磁盘空间。", Text); }
            catch (UnauthorizedAccessException) { MessageBox.Show(this, "未能保存麦克风设置。请检查应用数据文件夹权限。", Text); }
        }
    }

    private bool IsLocal(string address)
    {
        Uri uri;
        return Uri.TryCreate(address, UriKind.Absolute, out uri) && uri.Scheme == origin.Scheme &&
               uri.Host == origin.Host && uri.Port == origin.Port && uri.UserInfo.Length == 0;
    }

    private static void OpenInfo(string address)
    {
        Uri uri;
        if (!Uri.TryCreate(address, UriKind.Absolute, out uri) || uri.Scheme != "https" || uri.UserInfo.Length != 0) return;
        switch (uri.Host)
        {
            case "ielts.org":
            case "platform.openai.com":
            case "github.com":
            case "m.guangzhou.gedu.org":
            case "www.yeyulingfeng.com":
            case "shishiapcs.github.io":
            case "www.zipielts.com":
            case "joespeaking.com":
            case "mtoutiao.xdf.cn":
            case "www.sina.cn":
            case "www.rednote.com":
            case "www.xiaohongshu.com":
            case "www.engopen.art":
            case "ieltsspeak.cn":
            case "ielts.xdf.cn":
                Process.Start(new ProcessStartInfo(uri.AbsoluteUri) { UseShellExecute = true });
                break;
        }
    }

    private bool checkingClose;
    private async void CloseRequested(object sender, FormClosingEventArgs e)
    {
        if (closing || view.CoreWebView2 == null) return;
        e.Cancel = true;
        if (checkingClose) return;
        checkingClose = true;
        try
        {
            string state = await view.ExecuteScriptAsync(
                "(() => { const talk = typeof Talk === 'undefined' ? 'idle' : Talk.closeState(); " +
                "if (window.mockReviewInProgress && window.mockReviewInProgress()) return 'grading'; " +
                "if (talk === 'saving' || (typeof Recorder !== 'undefined' && Recorder.isFinalizing())) return 'saving'; " +
                "if (talk === 'recording' || (typeof Recorder !== 'undefined' && " +
                "(Recorder.liveSeconds() !== null || Recorder.hasUnsavedAudio()))) return 'recording'; return 'idle'; })()");
            if (state == "\"grading\"")
            {
                MessageBox.Show(this, "本场评分正在生成，请等复盘保存后再关闭。", Text);
                return;
            }
            if (state == "\"saving\"")
            {
                MessageBox.Show(this, "录音正在保存。请稍候再关闭。", Text);
                return;
            }
            if (state == "\"recording\"" && MessageBox.Show(this,
                "录音仍在进行或尚未保存完整。确认现在退出？建议先停止录音并等待保存。", Text,
                MessageBoxButtons.YesNo, MessageBoxIcon.Warning, MessageBoxDefaultButton.Button2) != DialogResult.Yes) return;
        }
        catch (InvalidOperationException) { /* The renderer already exited. */ }
        catch (COMException) { /* The renderer already exited. */ }
        finally { checkingClose = false; }
        closing = true;
        BeginInvoke(new Action(Close));
    }

    protected override void OnFormClosed(FormClosedEventArgs e)
    {
        if (job != null) job.Dispose();
        if (service != null)
        {
            try { if (!service.HasExited) service.Kill(); } catch (InvalidOperationException) { }
            service.Dispose();
        }
        base.OnFormClosed(e);
    }
}
