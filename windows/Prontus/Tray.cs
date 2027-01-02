using System;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Interop;
using Forms = System.Windows.Forms;

namespace Prontus;

/// <summary>The icon by the clock, its menu, and Windows notifications.</summary>
internal sealed class Tray : IDisposable
{
    private readonly Forms.NotifyIcon _icon;
    private readonly ContextMenu _menu = new();
    private readonly string _name;

    public Tray(string name, Action show, Action talk, Action stop, Action window, Action quit)
    {
        _name = name;
        using var stream = Application.GetResourceStream(new Uri("pack://application:,,,/prontus.ico"))!.Stream;
        _icon = new Forms.NotifyIcon { Icon = new System.Drawing.Icon(stream, Forms.SystemInformation.SmallIconSize), Text = name, Visible = true };
        Add("Show the bar", show);
        Add("Talk", talk);
        Add("Stop", stop);
        Add("Open " + name, window);
        _menu.Items.Add(new Separator());
        Add("Quit", quit);
        _icon.MouseUp += (_, e) =>
        {
            if (e.Button == Forms.MouseButtons.Left) show();
            else if (e.Button == Forms.MouseButtons.Right)
            {
                _menu.IsOpen = true;
                if (PresentationSource.FromVisual(_menu) is HwndSource source) Native.SetForegroundWindow(source.Handle);  // so a click elsewhere closes it
            }
        };
        _icon.BalloonTipClicked += (_, _) => show();
    }

    private void Add(string text, Action action)
    {
        var item = new MenuItem { Header = text };
        item.Click += (_, _) => action();
        _menu.Items.Add(item);
    }

    public void Listening(bool on) => _icon.Text = on ? _name + " is listening" : _name;

    public void Notify(string text)
    {
        if (text.Length > 0) _icon.ShowBalloonTip(5000, _name, text.Length > 240 ? text[..240] : text, Forms.ToolTipIcon.None);
    }

    public void Dispose()
    {
        _icon.Visible = false;
        _icon.Dispose();
    }
}
