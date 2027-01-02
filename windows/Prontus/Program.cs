using System;
using System.IO;
using System.IO.Pipes;
using System.Linq;
using System.Security.Principal;
using System.Threading;

namespace Prontus;

internal static class Program
{
    /// <summary>All that a second start, or a jump list entry, may ask of the running app. Never words for a request.</summary>
    private static readonly string[] Verbs = ["--show", "--talk", "--stop", "--window"];

    private static string Name => "prontus-app-" + WindowsIdentity.GetCurrent().User?.Value;

    [STAThread]
    private static int Main(string[] args)
    {
        var selftest = args.Length == 2 && args[0] == "--selftest" ? Path.GetFullPath(args[1]) : null;
        var verb = args.FirstOrDefault(a => Verbs.Contains(a));
        using var only = new Mutex(true, Name, out var first);
        if (!first)
        {
            Tell(verb ?? "--show");
            return 0;
        }
        _ = Native.SetCurrentProcessExplicitAppUserModelID("Prontus.App");  // the same as the Start menu entry the installer makes
        var app = new App(selftest, verb);
        var listening = new Thread(() => Listen(app)) { IsBackground = true, Name = "second starts" };
        listening.Start();
        var code = app.Run();
        GC.KeepAlive(only);
        return code;
    }

    private static void Tell(string verb)
    {
        try
        {
            using var pipe = new NamedPipeClientStream(".", Name, PipeDirection.Out, PipeOptions.CurrentUserOnly);
            pipe.Connect(3000);
            using var writer = new StreamWriter(pipe);
            writer.WriteLine(verb);
        }
        catch (Exception e) when (e is IOException or TimeoutException or UnauthorizedAccessException) { }
    }

    private static void Listen(App app)
    {
        while (true)
        {
            try
            {
                using var pipe = new NamedPipeServerStream(Name, PipeDirection.In, 1, PipeTransmissionMode.Byte, PipeOptions.CurrentUserOnly);
                pipe.WaitForConnection();
                using var reader = new StreamReader(pipe);
                var verb = reader.ReadLine();
                if (verb is not null && Verbs.Contains(verb)) app.Dispatcher.BeginInvoke(() => app.Do(verb));
            }
            catch (IOException) { Thread.Sleep(200); }
        }
    }
}
