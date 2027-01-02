using System;
using System.IO;
using System.Text.Json;
using System.Threading.Tasks;
using System.Windows;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.Wpf;

namespace Prontus;

/// <summary>
/// The main window: the same page the Mac shows, in Edge's WebView2. There is no server and no network: the page can only
/// send messages to the engine, and it cannot go to another address.
/// </summary>
internal sealed class MainPage : Window
{
    private readonly Engine _engine;
    private readonly WebView2 _web = new();
    private string _open;
    public bool Ready { get; private set; }

    public MainPage(Engine engine, string name, string mark, string html, string open)
    {
        _engine = engine;
        _open = open;
        Title = name + mark;
        Width = 960;
        Height = Math.Min(680, SystemParameters.WorkArea.Height);
        MinWidth = 720;
        MinHeight = Math.Min(520, SystemParameters.WorkArea.Height);
        WindowStartupLocation = WindowStartupLocation.CenterScreen;
        Background = Theme.Solid;
        Icon = System.Windows.Media.Imaging.BitmapFrame.Create(new Uri("pack://application:,,,/prontus.ico"));
        Content = _web;
        SourceInitialized += (_, _) => Native.Dress(this, acrylic: false);
        Loaded += async (_, _) => await Start(html);
        Closed += (_, _) => _web.Dispose();
    }

    private async Task Start(string html)
    {
        try
        {
            var data = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Prontus", "webview");
            var environment = await CoreWebView2Environment.CreateAsync(null, data);
            await _web.EnsureCoreWebView2Async(environment);
            var core = _web.CoreWebView2;
            core.Settings.AreDevToolsEnabled = false;
            core.Settings.AreDefaultContextMenusEnabled = false;
            core.Settings.AreBrowserAcceleratorKeysEnabled = false;
            core.Settings.IsStatusBarEnabled = false;
            core.Settings.IsZoomControlEnabled = false;
            core.NavigationStarting += (_, e) => e.Cancel = !e.Uri.StartsWith("data:", StringComparison.Ordinal) && e.Uri != "about:blank";
            core.NewWindowRequested += (_, e) => e.Handled = true;
            core.WebMessageReceived += (_, e) => _engine.Send(new { t = "desk", body = e.TryGetWebMessageAsString() });
            _web.NavigateToString(html);
        }
        catch (Exception e) when (e is WebView2RuntimeNotFoundException or InvalidOperationException or System.Runtime.InteropServices.COMException)
        {
            Content = new System.Windows.Controls.TextBlock
            {
                Text = "This window needs Microsoft Edge WebView2, which is missing or broken.\nGet it from https://developer.microsoft.com/microsoft-edge/webview2\nThe bar and your shortcuts work without it.",
                Margin = new Thickness(32),
                TextWrapping = TextWrapping.Wrap,
                Foreground = Theme.Ink,
            };
        }
    }

    public void Run(string script)
    {
        if (Ready) _ = _web.CoreWebView2.ExecuteScriptAsync(script);
    }

    public void PageReady()
    {
        Ready = true;
        if (_open.Length > 0) OpenPage(_open);
    }

    public void OpenPage(string page)
    {
        _open = page;
        if (Ready) Run($"window.fromApp && window.fromApp({JsonSerializer.Serialize(JsonSerializer.Serialize(new { open = page.Length > 0 ? page : "home" }))})");
    }

    public async Task Capture(string file)
    {
        await using var stream = File.Create(file);
        await _web.CoreWebView2.CapturePreviewAsync(CoreWebView2CapturePreviewImageFormat.Png, stream);
    }
}
