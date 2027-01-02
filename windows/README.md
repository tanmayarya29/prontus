# Prontus for Windows

A native Windows app (C#, WPF) around the same engine the Mac runs. The app draws the bar, the tray icon, the questions and
the notifications, and registers the shortcuts with Windows. The main window is the page the Mac shows, in WebView2. The
engine runs hidden inside, from a copy of Python that the installer brings, and talks to the app over its own stdin and
stdout (`src/prontus/pc/host.py`). Nobody else can reach those pipes, so no other program can answer a question.

- Build the installer: `powershell -ExecutionPolicy Bypass -File windows\build.ps1`
- Work on the app: set `PRONTUS_PYTHON` to a Python that has Prontus installed, then `dotnet run --project windows\Prontus`
- Try the whole app on a real desktop: `Prontus.exe --selftest some-folder` leaves `report.txt` and pictures there

Rules: a new way to act belongs in the engine, behind `Engine._gate`, never in the app. Every window of ours ends its title
with the mark from `pc/__init__.py`, so the engine can never click or type in it.
