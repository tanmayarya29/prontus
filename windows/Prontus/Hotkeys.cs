using System;
using System.Collections.Generic;
using System.Globalization;
using System.Windows.Interop;

namespace Prontus;

/// <summary>The owner's shortcuts, registered with Windows itself, so they work everywhere and never reach the app underneath.</summary>
internal sealed class Hotkeys : IDisposable
{
    private readonly HwndSource _source;
    private readonly Dictionary<int, string> _actions = new();
    public event Action<string>? Pressed;

    public Hotkeys()
    {
        _source = new HwndSource(new HwndSourceParameters("Prontus shortcuts") { ParentWindow = new IntPtr(-3) });  // a window for messages only
        _source.AddHook(Hook);
    }

    private IntPtr Hook(IntPtr window, int message, IntPtr wParam, IntPtr lParam, ref bool handled)
    {
        if (message == Native.WmHotkey && _actions.TryGetValue(wParam.ToInt32(), out var action))
        {
            handled = true;
            Pressed?.Invoke(action);
        }
        return IntPtr.Zero;
    }

    /// <summary>Returns the shortcuts that another program already holds.</summary>
    public List<string> Register(IEnumerable<KeyValuePair<string, string>> keys)
    {
        var taken = new List<string>();
        var number = 1;
        foreach (var (chord, action) in keys)
        {
            if (!Parse(chord, out var modifiers, out var key) || !Native.RegisterHotKey(_source.Handle, number, modifiers | Native.ModNoRepeat, key))
            {
                taken.Add(chord);
                continue;
            }
            _actions[number++] = action;
        }
        return taken;
    }

    /// <summary>Shortcuts are written the Mac's way everywhere: "cmd" means Ctrl on a PC.</summary>
    public static bool Parse(string chord, out uint modifiers, out uint key)
    {
        modifiers = 0;
        key = 0;
        var parts = chord.ToLowerInvariant().Split('+');
        for (var i = 0; i < parts.Length - 1; i++)
        {
            var one = parts[i] switch { "ctrl" or "cmd" => Native.ModControl, "alt" => Native.ModAlt, "shift" => Native.ModShift, "win" => Native.ModWin, _ => 0u };
            if (one == 0) return false;
            modifiers |= one;
        }
        var last = parts[^1];
        key = last switch
        {
            "space" => 0x20,
            "." => 0xBE,
            "," => 0xBC,
            "escape" => 0x1B,
            _ when last.Length == 1 && char.IsAsciiLetterOrDigit(last[0]) => char.ToUpperInvariant(last[0]),
            _ when last.Length > 1 && last[0] == 'f' && int.TryParse(last.AsSpan(1), NumberStyles.None, CultureInfo.InvariantCulture, out var f) && f is >= 1 and <= 12 => (uint)(0x6F + f),
            _ => 0,
        };
        return key != 0 && modifiers != 0;
    }

    public void Dispose()
    {
        foreach (var number in _actions.Keys) Native.UnregisterHotKey(_source.Handle, number);
        _source.Dispose();
    }
}
