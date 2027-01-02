using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text.Json;
using System.Threading.Tasks;
using System.Windows;

namespace Prontus;

/// <summary>
/// `Prontus.exe --selftest folder` tries the real app on a real Windows desktop and leaves pictures of it. CI runs it on
/// the installed app, so what is tried is what people get.
/// </summary>
internal sealed partial class App
{
    private readonly List<string> _report = new();
    private bool _good = true;

    private void Check(bool good, string what)
    {
        _good &= good;
        _report.Add((good ? "ok   " : "FAIL ") + what);
        File.WriteAllLines(Path.Combine(_selftest!, "report.txt"), _report);
    }

    private static async Task<bool> Until(Func<bool> done, int seconds = 30)
    {
        var watch = Stopwatch.StartNew();
        while (watch.Elapsed.TotalSeconds < seconds)
        {
            if (done()) return true;
            await Task.Delay(100);
        }
        return false;
    }

    private static void Press(params byte[] keys)
    {
        foreach (var key in keys) Native.keybd_event(key, 0, 0, UIntPtr.Zero);
        foreach (var key in keys.Reverse()) Native.keybd_event(key, 0, 2, UIntPtr.Zero);
    }

    private void Picture(string name)
    {
        var screen = System.Windows.Forms.Screen.PrimaryScreen!.Bounds;
        using var image = new System.Drawing.Bitmap(screen.Width, screen.Height);
        using (var drawing = System.Drawing.Graphics.FromImage(image)) drawing.CopyFromScreen(screen.Location, System.Drawing.Point.Empty, screen.Size);
        image.Save(Path.Combine(_selftest!, name + ".png"), System.Drawing.Imaging.ImageFormat.Png);
    }

    private async void StartSelfTest(string folder)
    {
        Directory.CreateDirectory(folder);
        try
        {
            var watch = Stopwatch.StartNew();
            var up = await Until(() => _bar is not null, 60);
            Check(up, $"The engine started and said hello ({watch.ElapsedMilliseconds} ms)");
            if (!up) return;
            var bar = _bar!;
            Check(_takenKeys.Count == 0, "Shortcuts registered with Windows " + string.Join(", ", _takenKeys));

            Press(0x11, 0x12, 0x20);  // Ctrl+Alt+Space
            Check(await Until(() => bar.IsVisible, 5), "Ctrl+Alt+Space shows the bar");
            await Task.Delay(700);
            Picture("bar");
            Press(0x11, 0x12, 0x20);
            Check(await Until(() => !bar.IsVisible, 5), "Ctrl+Alt+Space hides it again");

            var before = Process.GetProcesses().Where(p => p.ProcessName.Contains("notepad", StringComparison.OrdinalIgnoreCase)).Select(p => p.Id).ToHashSet();
            _engine.LetItTakeFocus();
            _engine.Send(new { t = "ask", text = "open Notepad" });
            Check(await Until(() => Process.GetProcesses().Any(p => p.ProcessName.Contains("notepad", StringComparison.OrdinalIgnoreCase) && !before.Contains(p.Id))),
                "\"open Notepad\" through the app opens Notepad");
            Check(await Until(() => bar.Status.StartsWith("Done", StringComparison.Ordinal)), "The bar says it is done: " + bar.Status);

            _engine.Send(new { t = "ask", text = "what can you do" });
            Check(await Until(() => bar.Reply.Length > 0), "An answer is shown on the bar");
            await Task.Delay(700);
            Picture("answer");
            bar.Hide();

            Do("--window");
            var ready = await Until(() => _window is { Ready: true }, 40);
            Check(ready, "The main window's page loaded and reached the engine");
            if (ready)
            {
                await Task.Delay(2500);
                Picture("window");
                await _window!.Capture(Path.Combine(folder, "window-page.png"));
                _window.Close();
            }

            using var question = JsonDocument.Parse(JsonSerializer.Serialize(new { id = 999, title = _name + " check" + _mark, question = "Delete the file report.docx?\n\nI am asking because it deletes.", seconds = 60 }));
            Ask(question.RootElement);
            await Task.Delay(900);
            Picture("confirm");
            var dialog = _asking!;
            Native.SetForegroundWindow(new System.Windows.Interop.WindowInteropHelper(dialog).Handle);
            Press(0x59);  // the Y key must not answer it
            await Task.Delay(200);
            Press(0x0D);  // and Enter means no
            Check(await Until(() => _asking is null, 5) && !dialog.Yes, "Enter on the question is a no");
        }
        catch (Exception e)
        {
            Check(false, e.ToString());
        }
        finally
        {
            _stopping = true;
            Shutdown(_good ? 0 : 1);
        }
    }
}
