using System;
using System.Collections.Generic;
using System.Linq;
using System.Text.Json;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Automation.Peers;
using System.Windows.Controls;
using System.Windows.Input;
using System.Windows.Interop;
using System.Windows.Media;
using System.Windows.Media.Animation;
using System.Windows.Shapes;
using System.Windows.Shell;

namespace Prontus;

/// <summary>The floating bar: type or talk, see what it is doing, read the answer.</summary>
internal sealed class Bar : Window
{
    private const double Wide = 580;
    private readonly Engine _engine;
    private readonly Action _openWindow;
    private Border _card = null!;
    private Ellipse _dot = null!;
    private TextBox _input = null!;
    private TextBlock _status = null!, _hint = null!;
    private TextBox _reply = null!;  // a box, so that an answer can be selected and copied
    private ScrollViewer _scroll = null!;
    private Button _mic = null!;
    private string _mood = "idle";
    private bool _moved, _listening;

    public string Status => _status.Text;
    public string Reply => _reply.Text;

    public Bar(Engine engine, string name, string mark, Action openWindow)
    {
        _engine = engine;
        _openWindow = openWindow;
        Title = name + mark;  // the mark keeps the engine from ever clicking or typing in our own windows
        Width = Wide;
        SizeToContent = SizeToContent.Height;
        WindowStyle = WindowStyle.None;
        ResizeMode = ResizeMode.NoResize;
        Topmost = true;
        ShowInTaskbar = false;
        FontFamily = new FontFamily("Segoe UI Variable Text, Segoe UI, Nirmala UI");
        FontSize = 13.5;
        WindowChrome.SetWindowChrome(this, new WindowChrome { CaptionHeight = 0, ResizeBorderThickness = new Thickness(0), GlassFrameThickness = new Thickness(-1) });
        Build(name);
        SourceInitialized += (_, _) => Native.Dress(this, acrylic: true);
        SizeChanged += (_, _) => Place();  // a longer answer grows upward, not off the screen
        PreviewKeyDown += (_, e) => { if (e.Key == Key.Escape) { e.Handled = true; Hide(); } };
        Closing += (_, e) => { e.Cancel = true; Hide(); };
    }

    /// <summary>Drawn again when Windows goes light or dark.</summary>
    public void Repaint()
    {
        var (status, reply, text) = (_status.Text, _reply.Text, _input.Text);
        Build(Title.TrimEnd('\u2063'));
        (_status.Text, _input.Text) = (status, text);
        SetReply(reply);
        ShowMic();
        var mood = _mood;
        _mood = "";
        SetMood(mood);
        Native.Dress(this, acrylic: true);
    }

    private void Build(string name)
    {
        Foreground = Theme.Ink;
        Background = Native.Glass ? Brushes.Transparent : Theme.Solid;
        _dot = new Ellipse { Width = 9, Height = 9, Fill = Theme.Accent, Margin = new Thickness(4, 0, 12, 0), RenderTransformOrigin = new Point(.5, .5), RenderTransform = new ScaleTransform(1, 1) };
        _input = new TextBox { Background = Brushes.Transparent, BorderThickness = new Thickness(0), Foreground = Theme.Ink, CaretBrush = Theme.Ink, FontSize = 15.5, VerticalContentAlignment = VerticalAlignment.Center, MaxLength = 2000 };
        AutomationProperties.SetName(_input, "Ask " + name);
        _hint = new TextBlock { Text = "Ask " + name, Foreground = Theme.Soft, FontSize = 15.5, IsHitTestVisible = false, VerticalAlignment = VerticalAlignment.Center, Margin = new Thickness(3, 0, 0, 0) };
        _input.TextChanged += (_, _) => _hint.Visibility = _input.Text.Length == 0 ? Visibility.Visible : Visibility.Collapsed;
        _input.KeyDown += (_, e) => { if (e.Key == Key.Enter) { e.Handled = true; Submit(); } };

        _mic = Theme.IconButton(Theme.Mic, "Microphone", () => _engine.Send(new { t = "talk" }));
        var buttons = new StackPanel { Orientation = Orientation.Horizontal };
        buttons.Children.Add(_mic);
        buttons.Children.Add(Theme.IconButton(Theme.Stop, "Stop", () => _engine.Send(new { t = "stop" })));
        buttons.Children.Add(Theme.IconButton(Theme.Open, "Open window", _openWindow));
        buttons.Children.Add(Theme.IconButton(Theme.Close, "Hide", Hide));

        var top = new DockPanel { Height = 38 };
        DockPanel.SetDock(_dot, Dock.Left);
        DockPanel.SetDock(buttons, Dock.Right);
        top.Children.Add(_dot);
        top.Children.Add(buttons);
        var field = new Grid();
        field.Children.Add(_hint);
        field.Children.Add(_input);
        top.Children.Add(field);

        _status = new TextBlock { Text = "Ready", Foreground = Theme.Soft, FontSize = 12, Margin = new Thickness(25, 0, 4, 2), TextTrimming = TextTrimming.CharacterEllipsis };
        _reply = new TextBox { IsReadOnly = true, TextWrapping = TextWrapping.Wrap, Background = Brushes.Transparent, BorderThickness = new Thickness(0), Foreground = Theme.Ink, Margin = new Thickness(2, 10, 8, 4) };
        // A text box keeps the wheel to itself; the answer has to scroll.
        _reply.PreviewMouseWheel += (_, e) => { e.Handled = true; _scroll.ScrollToVerticalOffset(_scroll.VerticalOffset - e.Delta / 3.0); };
        AutomationProperties.SetName(_reply, "Answer");
        AutomationProperties.SetLiveSetting(_reply, AutomationLiveSetting.Polite);
        AutomationProperties.SetLiveSetting(_status, AutomationLiveSetting.Polite);
        _scroll = new ScrollViewer
        {
            Content = new Border { BorderBrush = Theme.Line, BorderThickness = new Thickness(0, 1, 0, 0), Child = _reply, Margin = new Thickness(0, 8, 0, 0) },
            MaxHeight = 280,
            VerticalScrollBarVisibility = ScrollBarVisibility.Auto,
            Visibility = Visibility.Collapsed,
        };

        var stack = new StackPanel();
        stack.Children.Add(top);
        stack.Children.Add(_status);
        stack.Children.Add(_scroll);
        _card = new Border { Child = stack, Padding = new Thickness(12, 9, 10, 9), Background = Theme.Tint, BorderBrush = Theme.Line, BorderThickness = new Thickness(1), RenderTransform = new TranslateTransform() };
        _card.MouseLeftButtonDown += (_, e) =>
        {
            if (e.ButtonState != MouseButtonState.Pressed) return;
            var (left, top) = (Left, Top);
            DragMove();
            _moved |= Left != left || Top != top;  // once put somewhere by hand, it stays there
        };
        Content = _card;
    }

    private void Submit()
    {
        var text = _input.Text.Trim();
        if (text.Length == 0) return;
        _input.Clear();
        _engine.LetItTakeFocus();
        Hide();  // first, so that the app underneath is in front again when the engine looks
        _engine.Send(new { t = "ask", text });
    }

    public void Present(bool focus)
    {
        var appearing = !IsVisible;
        ShowActivated = focus;
        Show();
        Place();
        if (appearing && SystemParameters.ClientAreaAnimation)
        {
            var ease = new CubicEase { EasingMode = EasingMode.EaseOut };
            var time = TimeSpan.FromMilliseconds(200);
            _card.BeginAnimation(OpacityProperty, new DoubleAnimation(0, 1, time) { EasingFunction = ease });
            ((TranslateTransform)_card.RenderTransform).BeginAnimation(TranslateTransform.YProperty, new DoubleAnimation(10, 0, time) { EasingFunction = ease });
        }
        if (!focus) return;
        Activate();
        Native.SetForegroundWindow(new WindowInteropHelper(this).Handle);
        _input.Focus();
    }

    /// <summary>Just above the taskbar, out of the way of the work.</summary>
    private void Place()
    {
        if (_moved || ActualHeight == 0) return;
        var area = SystemParameters.WorkArea;
        Left = area.Left + Math.Max(0, (area.Width - Wide) / 2);
        Top = Math.Max(area.Top, area.Bottom - ActualHeight - 12);
    }

    private void ShowMic()
    {
        ((Path)((Viewbox)_mic.Content).Child).Stroke = _listening ? Theme.Warm : Theme.Soft;
        var name = _listening ? "Turn microphone off" : "Turn microphone on";  // said, not only shown by colour
        _mic.ToolTip = name;
        AutomationProperties.SetName(_mic, name);
    }

    private static void Announce(UIElement element) =>
        UIElementAutomationPeer.CreatePeerForElement(element)?.RaiseAutomationEvent(AutomationEvents.LiveRegionChanged);

    public void Toggle()
    {
        if (IsVisible) Hide();
        else Present(focus: true);
    }

    private void SetReply(string text)
    {
        _reply.Text = text;
        _scroll.Visibility = text.Length == 0 ? Visibility.Collapsed : Visibility.Visible;
    }

    private void SetMood(string mood)
    {
        if (mood == _mood) return;
        _mood = mood;
        _dot.Fill = mood == "stopped" ? Theme.Warn : Theme.Accent;
        var scale = (ScaleTransform)_dot.RenderTransform;
        var beat = (mood is "working" or "thinking") && SystemParameters.ClientAreaAnimation
            ? new DoubleAnimation(1, 1.5, TimeSpan.FromMilliseconds(500)) { AutoReverse = true, RepeatBehavior = RepeatBehavior.Forever, EasingFunction = new SineEase() }
            : null;
        scale.BeginAnimation(ScaleTransform.ScaleXProperty, beat);
        scale.BeginAnimation(ScaleTransform.ScaleYProperty, beat);
    }

    /// <summary>One event from the engine, the same ones the other bars show.</summary>
    public void Apply(JsonElement data)
    {
        if (Text(data, "status") is { } status && status != _status.Text)
        {
            _status.Text = status;
            Announce(_status);
        }
        if (Text(data, "mood") is { } mood) SetMood(mood);
        if (data.TryGetProperty("mic", out var mic) && mic.ValueKind is JsonValueKind.True or JsonValueKind.False)
        {
            _listening = mic.GetBoolean();
            ShowMic();
        }
        var card = data.TryGetProperty("card", out var c) && c.ValueKind == JsonValueKind.Object ? Card(c) : "";
        var reply = card.Length > 0 ? card : Text(data, "reply");
        if (reply is null) return;
        SetReply(reply);
        if (reply.Length > 0) Announce(_reply);
        if (reply.Length > 0 && !IsVisible) Present(focus: false);  // the answer is worth seeing, without stealing the keyboard
    }

    private static string? Text(JsonElement data, string name) =>
        data.TryGetProperty(name, out var value) && value.ValueKind == JsonValueKind.String ? value.GetString() : null;

    /// <summary>A card as plain lines. Only ever shown as text, so nothing an app or a model wrote can run.</summary>
    private static string Card(JsonElement card)
    {
        var lines = new List<string?> { Text(card, "title"), Text(card, "sub") };
        foreach (var list in new[] { "items", "rows" })
        {
            if (!card.TryGetProperty(list, out var items) || items.ValueKind != JsonValueKind.Array || items.GetArrayLength() == 0) continue;
            foreach (var item in items.EnumerateArray())
                lines.Add(item.ValueKind switch
                {
                    JsonValueKind.Array => string.Join("   ", item.EnumerateArray().Select(v => v.ToString())),
                    JsonValueKind.Object => string.Join("   ", item.EnumerateObject().Where(p => p.Value.ValueKind == JsonValueKind.String).Select(p => p.Value.GetString())),
                    _ => item.ToString(),
                });
            break;
        }
        lines.Add(Text(card, "text"));
        return string.Join("\n", lines.Where(l => !string.IsNullOrEmpty(l)));
    }
}
