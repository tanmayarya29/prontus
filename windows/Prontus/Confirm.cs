using System;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Threading;

namespace Prontus;

/// <summary>
/// The question before something that cannot be taken back. Anything but a click on "Do it" is a no: Enter, Esc,
/// closing it and waiting too long all stop it. No letter answers it, because somebody may be typing right then.
/// </summary>
internal sealed class Confirm : Window
{
    public bool Yes { get; private set; }

    public Confirm(string title, string question, int seconds)
    {
        Title = title;  // ends in the mark, so the engine can never press these buttons itself
        Width = 440;
        SizeToContent = SizeToContent.Height;
        ResizeMode = ResizeMode.NoResize;
        Topmost = true;
        WindowStartupLocation = WindowStartupLocation.CenterScreen;
        FontFamily = new FontFamily("Segoe UI Variable Text, Segoe UI, Nirmala UI");
        FontSize = 13.5;
        Background = Theme.Solid;
        Foreground = Theme.Ink;

        var no = Make("Don't", Theme.Line, Theme.Ink);
        no.IsDefault = true;
        no.IsCancel = true;
        var yes = Make("Do it", Theme.Accent, Native.Dark ? Brushes.Black : Brushes.White);
        yes.IsEnabled = false;  // for a moment, so that a click already on its way does not answer it
        no.Click += (_, _) => Close();
        yes.Click += (_, _) => { Yes = true; Close(); };

        var buttons = new StackPanel { Orientation = Orientation.Horizontal, HorizontalAlignment = HorizontalAlignment.Right, Margin = new Thickness(0, 18, 0, 0) };
        // Windows order: the action first, the way out last. Enter and Esc still mean no.
        yes.Margin = new Thickness(0);
        buttons.Children.Add(yes);
        buttons.Children.Add(no);
        System.Windows.Automation.AutomationProperties.SetHelpText(no, question);  // read out with the focused button
        var body = new StackPanel { Margin = new Thickness(20) };
        body.Children.Add(new TextBlock { Text = question, TextWrapping = TextWrapping.Wrap });
        body.Children.Add(buttons);
        Content = body;

        SourceInitialized += (_, _) => Native.Dress(this, acrylic: false);
        var arm = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(500) };
        arm.Tick += (_, _) => { arm.Stop(); yes.IsEnabled = true; };
        var give = new DispatcherTimer { Interval = TimeSpan.FromSeconds(Math.Clamp(seconds, 1, 120)) };
        give.Tick += (_, _) => Close();
        Loaded += (_, _) => { arm.Start(); give.Start(); no.Focus(); Activate(); };
        Closed += (_, _) => { arm.Stop(); give.Stop(); };
    }

    private static Button Make(string text, Brush fill, Brush ink) => new()
    {
        Content = text,
        MinWidth = 88,
        Padding = new Thickness(16, 6, 16, 6),
        Margin = new Thickness(8, 0, 0, 0),
        Background = fill,
        Foreground = ink,
        BorderBrush = Brushes.Transparent,
        BorderThickness = new Thickness(2),
        FocusVisualStyle = null,
        Template = Theme.Flat(7),
    };
}
