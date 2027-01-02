using System;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Text.Json;
using System.Threading;

namespace Prontus;

/// <summary>
/// The engine, as a hidden child process. Only this app holds its pipes. The engine is the same code the Mac runs, so a
/// request, and every safety rule, behaves the same on both.
/// </summary>
internal sealed class Engine : IDisposable
{
    private readonly object _write = new();
    private Process? _process;
    private StreamWriter? _log;
    private bool _closing;

    public event Action<JsonElement>? Message;
    public event Action? Died;

    public static string Home =>
        Environment.GetEnvironmentVariable("PRONTUS_HOME") is { Length: > 0 } home ? home
        : Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), ".prontus");

    /// <summary>The Python the installer puts next to the app. PRONTUS_PYTHON is for working on the code.</summary>
    private static string Python =>
        Environment.GetEnvironmentVariable("PRONTUS_PYTHON") is { Length: > 0 } other ? other
        : Path.Combine(AppContext.BaseDirectory, "python", "python.exe");

    private static ProcessStartInfo Command(params string[] arguments)
    {
        var start = new ProcessStartInfo(Python)
        {
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardInput = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            StandardInputEncoding = new UTF8Encoding(false),
            StandardOutputEncoding = Encoding.UTF8,
            StandardErrorEncoding = Encoding.UTF8,
        };
        start.ArgumentList.Add("-m");
        start.ArgumentList.Add("prontus");
        foreach (var argument in arguments) start.ArgumentList.Add(argument);
        start.Environment["PYTHONUTF8"] = "1";
        start.Environment["PYTHONNOUSERSITE"] = "1";
        start.Environment["PRONTUS_APP_PID"] = Environment.ProcessId.ToString(System.Globalization.CultureInfo.InvariantCulture);
        start.Environment["PRONTUS_APP_EXE"] = Environment.ProcessPath;
        return start;
    }

    /// <summary>A first start writes settings that need no model, the same ones the one line installer writes.</summary>
    public static void FirstRun()
    {
        if (File.Exists(Path.Combine(Home, "config.toml"))) return;
        using var process = Process.Start(Command("init", "--planner", "none", "--language", "both"))!;
        process.StandardInput.Close();
        process.BeginOutputReadLine();
        process.BeginErrorReadLine();
        process.WaitForExit(60_000);
    }

    public void Start()
    {
        Directory.CreateDirectory(Home);
        _log = new StreamWriter(new FileStream(Path.Combine(Home, "app.log"), FileMode.Create, FileAccess.Write, FileShare.ReadWrite)) { AutoFlush = true };
        _process = new Process { StartInfo = Command("host"), EnableRaisingEvents = true };
        _process.ErrorDataReceived += (_, e) => { if (e.Data is not null) Log(e.Data); };
        _process.Exited += (_, _) => { if (!_closing) Died?.Invoke(); };
        _process.Start();
        _process.BeginErrorReadLine();
        new Thread(Read) { IsBackground = true, Name = "engine" }.Start();
    }

    private void Log(string line)
    {
        lock (_write)
        {
            try { _log?.WriteLine(line); }
            catch (Exception e) when (e is IOException or ObjectDisposedException) { }
        }
    }

    private void Read()
    {
        var output = _process!.StandardOutput;
        while (output.ReadLine() is { } line)
        {
            try
            {
                using var document = JsonDocument.Parse(line);
                Message?.Invoke(document.RootElement.Clone());
            }
            catch (JsonException) { Log("Not a message: " + line); }
        }
    }

    public void Send(object message)
    {
        var line = JsonSerializer.Serialize(message);
        lock (_write)
        {
            try
            {
                _process?.StandardInput.Write(line + "\n");
                _process?.StandardInput.Flush();
            }
            catch (Exception e) when (e is IOException or InvalidOperationException or ObjectDisposedException) { }
        }
    }

    /// <summary>
    /// Windows lets only the program in front say who may take the keyboard next. This says it before a request, so the
    /// engine can bring the app it opens to the front.
    /// </summary>
    public void LetItTakeFocus()
    {
        if (_process is { HasExited: false }) Native.AllowSetForegroundWindow(-1);  // -1: the engine and whatever it starts
    }

    public void Dispose()
    {
        _closing = true;
        Send(new { t = "quit" });
        try
        {
            _process?.StandardInput.Close();
            if (_process?.WaitForExit(4000) == false) _process.Kill();
        }
        catch (Exception e) when (e is IOException or InvalidOperationException or System.ComponentModel.Win32Exception) { }
        lock (_write) { _log?.Dispose(); _log = null; }
        _process?.Dispose();
    }
}
