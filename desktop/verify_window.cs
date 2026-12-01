using System;
using System.Diagnostics;
using System.Threading;
using System.Windows.Automation;

// Inspect only the native process launched by the packaged test.
internal static class VerifyWindow
{
    private static AutomationElement WaitForControl(Process app, string id)
    {
        Stopwatch startup = Stopwatch.StartNew();
        do
        {
            app.Refresh();
            if (app.HasExited) throw new InvalidOperationException("Native app exited during startup");
            try
            {
                if (app.MainWindowHandle != IntPtr.Zero)
                {
                    var window = AutomationElement.FromHandle(app.MainWindowHandle);
                    var control = window.FindFirst(TreeScope.Descendants,
                        new PropertyCondition(AutomationElement.AutomationIdProperty, id));
                    if (control != null) return control;
                }
            }
            catch (ElementNotAvailableException) { /* WebView is still loading. */ }
            Thread.Sleep(200);
        } while (startup.Elapsed < TimeSpan.FromMinutes(1));
        throw new TimeoutException("Missing native WebView control: " + id);
    }

    [STAThread]
    public static int Main(string[] args)
    {
        try
        {
            using (var app = Process.GetProcessById(int.Parse(args[0])))
            {
                WaitForControl(app, "tab-library");
                var settings = WaitForControl(app, "key-settings-open");
                object action;
                if (settings.TryGetCurrentPattern(InvokePattern.Pattern, out action))
                    ((InvokePattern)action).Invoke();
                else if (settings.TryGetCurrentPattern(ExpandCollapsePattern.Pattern, out action))
                    ((ExpandCollapsePattern)action).Expand();
                else
                    throw new InvalidOperationException("Settings control cannot be invoked: " +
                        String.Join(", ", Array.ConvertAll(settings.GetSupportedPatterns(), p => p.ProgrammaticName)));
                WaitForControl(app, "recording-folder");
                WaitForControl(app, "microphone-access");
            }
            return 0;
        }
        catch (Exception error)
        {
            Console.Error.WriteLine(error.Message);
            return 1;
        }
    }
}
