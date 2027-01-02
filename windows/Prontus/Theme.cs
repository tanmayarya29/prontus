using System;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Markup;
using System.Windows.Media;
using Shapes = System.Windows.Shapes;

namespace Prontus;

/// <summary>Colours that follow the system's light or dark choice, line icons, and the two button styles.</summary>
internal static class Theme
{
    public const string Mic = "M12,3 A3,3 0 0 1 15,6 L15,11 A3,3 0 0 1 9,11 L9,6 A3,3 0 0 1 12,3 Z M5,11 A7,7 0 0 0 19,11 M12,18 L12,21";
    public const string Stop = "M8,6 L16,6 A2,2 0 0 1 18,8 L18,16 A2,2 0 0 1 16,18 L8,18 A2,2 0 0 1 6,16 L6,8 A2,2 0 0 1 8,6 Z";
    public const string Open = "M6,5 L18,5 A2,2 0 0 1 20,7 L20,17 A2,2 0 0 1 18,19 L6,19 A2,2 0 0 1 4,17 L4,7 A2,2 0 0 1 6,5 Z M4,10 L20,10";
    public const string Close = "M6,6 L18,18 M18,6 L6,18";

    public static SolidColorBrush Brush(byte a, byte r, byte g, byte b)
    {
        var brush = new SolidColorBrush(Color.FromArgb(a, r, g, b));
        brush.Freeze();
        return brush;
    }

    public static Brush Ink => Native.Dark ? Brush(255, 242, 242, 244) : Brush(255, 24, 24, 27);
    public static Brush Soft => Native.Dark ? Brush(255, 170, 170, 178) : Brush(255, 92, 92, 100);
    public static Brush Line => Native.Dark ? Brush(30, 255, 255, 255) : Brush(24, 0, 0, 0);
    public static Brush Accent => Native.Dark ? Brush(255, 63, 217, 191) : Brush(255, 11, 122, 119);
    public static Brush Warn => Brush(255, 217, 119, 6);
    /// <summary>The voice colour: the microphone while it listens.</summary>
    public static Brush Warm => Brush(255, 255, 166, 43);
    public static Brush Solid => Native.Dark ? Brush(255, 18, 23, 22) : Brush(255, 250, 252, 251);
    /// <summary>A thin tint over the blur, so that text stays readable on any wallpaper.</summary>
    public static Brush Tint => !Native.Glass ? Solid : Native.Dark ? Brush(150, 28, 28, 31) : Brush(170, 248, 248, 250);

    public static Shapes.Path Icon(string data, Brush stroke) => new()
    {
        Data = Geometry.Parse(data),
        Stroke = stroke,
        StrokeThickness = 1.6,
        StrokeStartLineCap = PenLineCap.Round,
        StrokeEndLineCap = PenLineCap.Round,
        StrokeLineJoin = PenLineJoin.Round,
        Width = 24,
        Height = 24,
        SnapsToDevicePixels = false,
    };

    public static ControlTemplate Flat(double radius) => (ControlTemplate)XamlReader.Parse($@"
<ControlTemplate xmlns='http://schemas.microsoft.com/winfx/2006/xaml/presentation' xmlns:x='http://schemas.microsoft.com/winfx/2006/xaml' TargetType='Button'>
  <Border x:Name='B' Background='{{TemplateBinding Background}}' BorderBrush='{{TemplateBinding BorderBrush}}' BorderThickness='{{TemplateBinding BorderThickness}}' CornerRadius='{radius}' Padding='{{TemplateBinding Padding}}'>
    <ContentPresenter HorizontalAlignment='Center' VerticalAlignment='Center'/>
  </Border>
  <ControlTemplate.Triggers>
    <Trigger Property='IsMouseOver' Value='True'><Setter TargetName='B' Property='Opacity' Value='0.75'/></Trigger>
    <Trigger Property='IsKeyboardFocused' Value='True'><Setter TargetName='B' Property='BorderBrush' Value='{(Native.Dark ? "#FFEEF3F2" : "#FF15201F")}'/></Trigger>
    <Trigger Property='IsEnabled' Value='False'><Setter TargetName='B' Property='Opacity' Value='0.45'/></Trigger>
    <Trigger Property='IsPressed' Value='True'><Setter TargetName='B' Property='Opacity' Value='0.55'/></Trigger>
  </ControlTemplate.Triggers>
</ControlTemplate>");

    public static Button IconButton(string icon, string name, Action click)
    {
        var button = new Button
        {
            Content = new Viewbox { Width = 17, Height = 17, Child = Icon(icon, Soft) },
            Width = 30,
            Height = 30,
            Margin = new Thickness(2, 0, 0, 0),
            Background = Brushes.Transparent,
            BorderBrush = Brushes.Transparent,
            BorderThickness = new Thickness(1),
            Template = Flat(8),
            ToolTip = name,
            FocusVisualStyle = null,  // the border below is the focus ring
            Cursor = System.Windows.Input.Cursors.Hand,
        };
        System.Windows.Automation.AutomationProperties.SetName(button, name);
        button.Click += (_, _) => click();
        return button;
    }
}
