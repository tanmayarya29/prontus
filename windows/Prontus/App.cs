using System;
using System.Collections.Generic;
using System.Text.Json;
using System.Windows;
using System.Windows.Shell;
using Microsoft.Win32;

namespace Prontus;

/// <summary>Puts the parts together: the engine on one side, the bar, window, tray and shortcuts on the other.</summary>
internal sealed partial class App : Application
{
    private readonly string? _selftest;
    private string? _verb;
    private readonly Engine _engine = new();
    private Bar? _bar;
    private MainPage? _window;
    private Tray? _tray;
    private Hotkeys? _hotkeys;
    private string _name = "Prontus", _mark = "\u2063", _page = "";
    private bool _stopping;
    private readonly List<string> _takenKeys = new();

    public App(string? selftest, string? verb)
    {
        _selftest = selftest;
        _verb = verb;
        ShutdownMode = ShutdownMode.OnExplicitShutdown;
    }

    protected override void OnStartup(StartupEventArgs e)
    {
        base.OnStartup(e);
        try
        {
            Engine.FirstRun();
            _engine.Message += message => Dispatcher.BeginInvoke(() => Receive(message));
            _engine.Died += () => Dispatcher.BeginInvoke(() => Fail($"{_name} stopped. What happened is in {System.IO.Path.Combine(Engine.Home, "app.log")}"));
            _engine.Start();
        }
        catch (Exception error) when (error is System.ComponentModel.Win32Exception or System.IO.IOException or UnauthorizedAccessException)
        {
            Fail($"{_name} could not start: {error.Message}\n\nRun the installer again. It repairs the app.");
        }
        if (_selftest is not null) StartSelfTest(_selftest);
    }

    private void Fail(string text)
    {
        if (_stopping) return;
        _stopping = true;
        if (_selftest is null) MessageBox.Show(text, _name + _mark, MessageBoxButton.OK, MessageBoxImage.Warning);
        else System.IO.File.WriteAllText(System.IO.Path.Combine(_selftest, "failed.txt"), text);
        Shutdown(1);
    }

    private void Receive(JsonElement message)
    {
        switch (message.GetProperty("t").GetString())
        {
            case "hello":
                Begin(message);
                break;
            case "busy":
                Fail("Another Prontus is already running. Quit it first, then open Prontus again.");
                break;
            case "bar":
                Status(message.GetProperty("data"));
                break;
            case "raise":
                _bar?.Present(focus: message.GetProperty("focus").GetBoolean());
                break;
            case "hide":
                _bar?.Hide();
                if (_window is { IsActive: true }) _window.WindowState = WindowState.Minimized;  // the request runs in the app underneath
                break;
            case "open":
                OpenWindow(message.GetProperty("page").GetString() ?? "");
                break;
            case "ready":
                _window?.PageReady();
                break;
            case "window":
                _window?.Run(message.GetProperty("script").GetString()!);
                break;
            case "confirm":
                Ask(message);
                break;
        }
    }

    private void Begin(JsonElement hello)
    {
        _name = hello.GetProperty("name").GetString()!;
        _mark = hello.GetProperty("mark").GetString()!;
        _page = hello.GetProperty("page").GetString()!;
        _bar = new Bar(_engine, _name, _mark, () => OpenWindow(""));
        _tray = new Tray(_name, () => Do("--show"), () => Do("--talk"), () => Do("--stop"), () => Do("--window"), Quit);
        _hotkeys = new Hotkeys();
        var keys = new Dictionary<string, string>();
        foreach (var pair in hello.GetProperty("keys").EnumerateObject()) keys[pair.Name] = pair.Value.GetString()!;
        _hotkeys.Pressed += action =>
        {
            if (action == "show") _bar.Toggle();
            else if (action == "talk") Do("--talk");  // with the bar, so that "Listening" and any problem are seen
            else if (action == "stop") _engine.Send(new { t = "stop" });
            else
            {
                _engine.LetItTakeFocus();
                _engine.Send(new { t = "ask", text = action });  // a request the owner gave this shortcut in their settings
            }
        };
        _takenKeys.AddRange(_hotkeys.Register(keys));
        if (_takenKeys.Count > 0) _tray.Notify("Another program already uses " + string.Join(", ", _takenKeys) + ". Change it in the settings file.");
        SystemEvents.SessionSwitch += OnSession;
        SystemEvents.UserPreferenceChanged += OnTheme;
        JumpTasks();
        if (_verb is not null) Do(_verb);
        else if (_selftest is null) _bar.Present(focus: true);
        _verb = null;
    }

    public void Do(string verb)
    {
        if (_bar is null) { _verb = verb; return; }
        if (verb == "--show") _bar.Present(focus: true);
        else if (verb == "--talk") { _bar.Present(focus: false); _engine.Send(new { t = "talk" }); }
        else if (verb == "--stop") _engine.Send(new { t = "stop" });
        else if (verb == "--window") OpenWindow("");
    }

    private void Status(JsonElement data)
    {
        if (_bar is null) return;
        _bar.Apply(data);
        if (data.TryGetProperty("mic", out var mic)) _tray?.Listening(mic.ValueKind == JsonValueKind.True);
        // A run that stopped short and left nothing on screen is said through Windows, so it is not missed.
        if (!_bar.IsVisible && data.TryGetProperty("mood", out var mood) && mood.GetString() == "stopped" && data.TryGetProperty("status", out var status))
            _tray?.Notify(status.GetString() ?? "");
    }

    private void OpenWindow(string page)
    {
        if (_bar is null) return;
        _bar.Hide();
        if (_window is null)
        {
            _window = new MainPage(_engine, _name, _mark, _page, page);
            _window.Closed += (_, _) => _window = null;
            _window.Show();
        }
        else
        {
            if (_window.WindowState == WindowState.Minimized) _window.WindowState = WindowState.Normal;
            _window.OpenPage(page);
        }
        _window.Activate();
    }

    private Confirm? _asking;

    private void Ask(JsonElement message)
    {
        var dialog = new Confirm(message.GetProperty("title").GetString()!, message.GetProperty("question").GetString()!, message.GetProperty("seconds").GetInt32());
        var id = message.GetProperty("id").GetInt32();
        _asking?.Close();
        _asking = dialog;
        dialog.Closed += (_, _) =>
        {
            if (_asking == dialog) _asking = null;
            _engine.Send(new { t = "answer", id, ok = dialog.Yes });
        };
        dialog.Show();
    }

    /// <summary>Nothing goes on running behind a locked screen.</summary>
    private void OnSession(object sender, SessionSwitchEventArgs e)
    {
        if (e.Reason is SessionSwitchReason.SessionLock or SessionSwitchReason.ConsoleDisconnect) _engine.Send(new { t = "stop" });
    }

    private void OnTheme(object sender, UserPreferenceChangedEventArgs e)
    {
        if (e.Category != UserPreferenceCategory.General) return;
        Dispatcher.BeginInvoke(() =>
        {
            _bar?.Repaint();
            if (_window is null) return;
            _window.Background = Theme.Solid;
            Native.Dress(_window, acrylic: false);
        });
    }

    /// <summary>Right-click the taskbar or Start entry: the same four things as the tray.</summary>
    private void JumpTasks()
    {
        var list = new JumpList();
        foreach (var (title, verb) in new[] { ("Show the bar", "--show"), ("Talk", "--talk"), ("Stop", "--stop"), ("Open the window", "--window") })
            list.JumpItems.Add(new JumpTask { Title = title, Arguments = verb, ApplicationPath = Environment.ProcessPath, IconResourcePath = Environment.ProcessPath });
        JumpList.SetJumpList(this, list);
    }

    private void Quit()
    {
        _stopping = true;
        Shutdown(0);
    }

    protected override void OnExit(ExitEventArgs e)
    {
        _stopping = true;
        SystemEvents.SessionSwitch -= OnSession;
        SystemEvents.UserPreferenceChanged -= OnTheme;
        _hotkeys?.Dispose();
        _tray?.Dispose();
        _engine.Dispose();
        base.OnExit(e);
    }
}
