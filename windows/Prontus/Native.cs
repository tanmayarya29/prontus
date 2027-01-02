using System;
using System.Runtime.InteropServices;
using System.Windows;
using System.Windows.Interop;
using Microsoft.Win32;

namespace Prontus;

/// <summary>The few Windows calls WPF has no name for: backdrop, corners, dark title bar, shortcuts and focus.</summary>
internal static class Native
{
    public const int WmHotkey = 0x0312;
    public const uint ModAlt = 1, ModControl = 2, ModShift = 4, ModWin = 8, ModNoRepeat = 0x4000;

    [DllImport("shell32.dll", CharSet = CharSet.Unicode)] public static extern int SetCurrentProcessExplicitAppUserModelID(string id);
    [DllImport("user32.dll", SetLastError = true)] public static extern bool RegisterHotKey(IntPtr window, int id, uint modifiers, uint key);
    [DllImport("user32.dll")] public static extern bool UnregisterHotKey(IntPtr window, int id);
    [DllImport("user32.dll")] public static extern bool AllowSetForegroundWindow(int processId);
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr window);
    [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] public static extern void keybd_event(byte key, byte scan, uint flags, UIntPtr extra);
    [DllImport("dwmapi.dll")] private static extern int DwmSetWindowAttribute(IntPtr window, int attribute, ref int value, int size);

    [StructLayout(LayoutKind.Sequential)] private struct Margins { public int Left, Right, Top, Bottom; }
    [DllImport("dwmapi.dll")] private static extern int DwmExtendFrameIntoClientArea(IntPtr window, ref Margins margins);

    private static void Set(IntPtr window, int attribute, int value) => _ = DwmSetWindowAttribute(window, attribute, ref value, sizeof(int));

    /// <summary>Windows 11 22H2 and later can draw blur behind a window. Before that the window is simply solid.</summary>
    public static bool HasBackdrop => Environment.OSVersion.Version.Build >= 22621;

    public static bool Dark
    {
        get
        {
            using var key = Registry.CurrentUser.OpenSubKey(@"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize");
            return key?.GetValue("AppsUseLightTheme") is int light && light == 0;
        }
    }

    public static bool Glass => HasBackdrop && Transparency && !SystemParameters.HighContrast;

    private static bool Transparency
    {
        get
        {
            using var key = Registry.CurrentUser.OpenSubKey(@"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize");
            return key?.GetValue("EnableTransparency") is not int on || on != 0;
        }
    }

    public static void Dress(Window window, bool acrylic)
    {
        var handle = new WindowInteropHelper(window).Handle;
        if (handle == IntPtr.Zero) return;
        Set(handle, 20, Dark ? 1 : 0);   // dark title bar and frame
        Set(handle, 33, 2);              // rounded corners
        if (!HasBackdrop) return;
        Set(handle, 38, Glass ? (acrylic ? 3 : 2) : 1);  // acrylic for the bar, Mica for the window
        if (!acrylic || !Glass) return;
        if (HwndSource.FromHwnd(handle) is { CompositionTarget: { } target }) target.BackgroundColor = System.Windows.Media.Colors.Transparent;
        var all = new Margins { Left = -1, Right = -1, Top = -1, Bottom = -1 };
        _ = DwmExtendFrameIntoClientArea(handle, ref all);
    }
}
