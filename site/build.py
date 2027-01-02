"""Builds the website into site/out: python site/build.py (needs the `markdown` package).

The guide page is made from docs/GUIDE.md, so the two cannot drift apart."""

import datetime
import json
import re
import shutil
from pathlib import Path

import markdown

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "site" / "out"
URL = "https://tanmayarya29.github.io/prontus/"
REPO = "https://github.com/tanmayarya29/prontus"
VERSION = re.search(r'__version__ = "(.+?)"', (ROOT / "src" / "prontus" / "__init__.py").read_text(encoding="utf-8"))[1]
GOOGLE = "zWSAZq-YgTXg763gTh8JMe7cXnHlB38gDe44uLkZQ6Q"  # proves to Search Console that the site is ours; it is public
INDEXNOW = "2c630780b73e5773240fdbe1e17efeb5"  # not a secret: it is served at this address so Bing and others accept our page list


def icon(path: str) -> str:
    return (f'<svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" '
            f'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{path}</svg>')


FEATURES = [
    ('<path d="M13 2 4 14h7l-1 8 9-12h-7z"/>', "No model for everyday commands",
     "Opening apps, clicking by name, typing, sound and searches are handled by plain code on your Mac."),
    ('<path d="M12 3a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3z"/><path d="M6 11a6 6 0 0 0 12 0M12 17v4"/>',
     "Hindi, English and more", "Commands like \u201cawaaz kam karo\u201d need no model. Share your screen to talk in more languages."),
    ('<path d="M12 3 5 6v5c0 5 3 8 7 10 4-2 7-5 7-10V6z"/><path d="m9 12 2 2 4-4"/>', "Asks before risky steps",
     "It asks before paying, deleting, or sending what you did not tell it to send."),
    ('<rect x="4" y="5" width="16" height="11" rx="2"/><path d="M2 20h20"/>', "Offline if you want",
     "Use a model on your Mac, or none. Claude and free cloud models are optional."),
]


def shot(name: str, words: str, alt: str) -> str:
    """A picture of the app from docs/shots, with a line under it."""
    head = (ROOT / "docs" / "shots" / f"{name}.png").read_bytes()[16:24]  # where a PNG keeps its size
    wide, high = int.from_bytes(head[:4], "big"), int.from_bytes(head[4:], "big")
    return f'<figure><img src="shots/{name}.png" width="{wide}" height="{high}" loading="lazy" alt="{alt}"><figcaption>{words}</figcaption></figure>'


# GitHub, Insights, Traffic. A dated copy: GitHub keeps only 14 days, and reading it needs the owner's sign-in.
TRAFFIC = [("1,799", "Git clones"), ("337", "Unique cloners"), ("75", "Page views"), ("16", "Unique visitors")]
TRAFFIC_NOTE = ("GitHub's traffic figures for 26 December 2026 to 1 January 2027. Clones include automated ones, "
                "such as our own test runs, so they are not a count of users.")


def traffic() -> str:
    figures = "".join(f"<div><dt>{what}</dt><dd>{count}</dd></div>" for count, what in TRAFFIC)
    return f'<dl class="traffic">{figures}</dl><p class="note">{TRAFFIC_NOTE}</p>'


# what people say, and what happens: the home page shows these
SAY = [
    ("open Notes and type buy milk", "Opens Notes and types it"),
    ("awaaz kam karo", "Turns the volume down"),
    ("youtube pe lofi chalao", "Plays lofi on YouTube"),
    ("set a timer for 10 minutes", "Starts a live timer"),
    ("aaj ka plan kya hai", "Shows your day as a card"),
    ("reply that Friday works", "Needs a model. Writes the reply, and asks before anything you did not tell it to send"),
]

# question, Prontus, Skydive, Apple Voice Control. Skydive as of 19 December 2026 (docs/RESEARCH.md).
COMPARE = [
    ("Price", "Free. A paid model is your choice", "From $100 a month", "Free, built into macOS"),
    ("How you ask", "In your own words", "In your own words", "Voice Control commands"),
    ("Everyday commands", "No model, on your Mac", "Cloud model", "Built into macOS"),
    ("Hindi and Hinglish", "Built for it", "Not tested by us", "Not tested by us"),
    ("Long visual jobs", "Weak", "Strong", "You direct each step"),
    ("Code you can read", "Yes, Apache-2.0", "No", "No"),
    ("Systems", "macOS on Apple Silicon. Windows and Linux are new", "macOS, Windows", "macOS"),
]


def compare() -> str:
    names = ("Prontus", "Skydive", "Apple Voice Control")
    head = "".join(f'<th scope="col">{n}</th>' for n in names)
    rows = "".join(f'<tr><th scope="row">{q}</th>' + "".join(f'<td data-label="{n}">{v}</td>' for n, v in zip(names, values, strict=True)) + "</tr>"
                   for q, *values in COMPARE)
    return f'<div class="table"><table class="compare"><thead><tr><th></th>{head}</tr></thead><tbody>{rows}</tbody></table></div>'


# the pages that answer one search each, linked from every footer
PAGES = [
    ("skydive-alternative.html", "Open source Skydive alternative"),
    ("offline-voice-control-mac.html", "Offline voice control"),
    ("hindi-voice-control-mac.html", "Hindi and Hinglish"),
    ("claude-code-mac-control.html", "Mac control for Claude Code"),
    ("faq.html", "Questions"),
]


# Set to True once a release carries Prontus-Setup.exe. Until then the button would be a "not found" page.
INSTALLER = False
SETUP = """<p><a class="button" href="https://github.com/tanmayarya29/prontus/releases/latest/download/Prontus-Setup.exe">Download for Windows</a></p>
<p>Windows 10 (1809) or later, 64-bit. A native app with a tray icon. Its main window uses Microsoft Edge WebView2, which most PCs
already have. It is not signed yet, so Windows SmartScreen warns: choose <b>More info</b>, then <b>Run anyway</b>. Remove it under
Settings, Apps. To update, run the new installer.</p>
<p>Or, for the command line version, in PowerShell:</p>"""
NOT_YET = "<p>A Windows installer is coming with the next release. Today, install the command line version in PowerShell:</p>"


# Copy buttons for the commands, and a way to stop the film. Without scripts the pages read the same.
SCRIPT = """<script>
const drawn = d => '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="' + d + '"/></svg>';
document.querySelectorAll("pre").forEach(pre => {
  if (!navigator.clipboard) return;
  const b = document.createElement("button"), said = document.createElement("span");
  b.type = "button"; b.className = "copy"; b.setAttribute("aria-label", "Copy command");
  b.innerHTML = drawn("M5.5 5.5h8v8h-8zM10.5 5.5v-3h-8v8h3");
  said.className = "said"; said.setAttribute("role", "status");
  const text = pre.textContent.trim();
  b.onclick = () => navigator.clipboard.writeText(text).then(() => { said.textContent = "Copied"; setTimeout(() => said.textContent = "", 1600); });
  const box = document.createElement("div"); box.className = "cmd"; pre.replaceWith(box); box.append(pre, b, said);
});
const film = document.getElementById("film"), stop = document.getElementById("pause");
if (film && stop && !matchMedia("(prefers-reduced-motion:reduce)").matches) {
  stop.hidden = false;
  stop.onclick = () => { const playing = film.getAttribute("src").endsWith(".gif"); film.src = playing ? "shots/card-day.png" : "shots/demo.gif"; stop.textContent = playing ? "Play the film" : "Stop the film"; };
}
</script>"""


def page(name: str, title: str, about: str, body: str, data: dict | None = None, questions: tuple = ()) -> None:
    graph = [data] if data else []
    if name != "index.html":
        graph.append({"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": "Prontus", "item": URL},
            {"@type": "ListItem", "position": 2, "name": title, "item": URL + name}]})
    if questions:
        body += ("" if name == "faq.html" else "<h2>Questions</h2>") + "".join(f"<details><summary>{q}</summary><p>{a}</p></details>" for q, a in questions)
        graph.append({"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
            {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in questions]})
    address = URL + ("" if name == "index.html" else name)
    proof = f'<meta name="google-site-verification" content="{GOOGLE}">' if name == "index.html" else ""
    ld = "".join(f'<script type="application/ld+json">{json.dumps(d)}</script>' for d in graph)
    more = "".join(f'<a href="{p}">{t}</a>' for p, t in PAGES) + f'<a href="{REPO}/blob/main/CONTRIBUTING.md">Contribute</a>'
    (OUT / name).write_text(f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title><meta name="description" content="{about}"><link rel="canonical" href="{address}">
<meta property="og:type" content="website"><meta property="og:site_name" content="Prontus"><meta property="og:title" content="{title}"><meta property="og:description" content="{about}">
<meta property="og:url" content="{address}"><meta property="og:image" content="{URL}shots/social.png">
<meta property="og:image:width" content="1200"><meta property="og:image:height" content="630"><meta property="og:image:alt" content="Prontus: say it, and your Mac does it">
<meta name="twitter:card" content="summary_large_image"><link rel="icon" href="icon.png"><link rel="stylesheet" href="style.css">{ld}
{proof}
</head><body><div class="wrap">
<nav aria-label="Main"><a class="home" href="./"><img src="icon.png" width="28" height="28" alt="">Prontus</a>
<a href="download.html">Download</a><a href="guide.html">Guide</a><a class="extra" href="{REPO}/blob/main/CONTRIBUTING.md">Contribute</a><a href="{REPO}">GitHub</a></nav>
<main>{body}</main>
<footer><p class="more">{more}</p>Prontus is open source under Apache-2.0. Version 0.5, early. Not affiliated with OpenAI or Anthropic.<p><a href="https://www.opensourcealternatives.to"><img src="https://www.opensourcealternatives.to/badge-osa.svg" alt="As seen on Open Source Alternatives" height="28"></a></p></footer>
</div>{SCRIPT}</body></html>
""", encoding="utf-8")


def build() -> None:
    shutil.rmtree(OUT, ignore_errors=True)
    OUT.mkdir(parents=True)
    for f in (ROOT / "site" / "style.css", ROOT / "docs" / "icon.png", ROOT / "docs" / "window.png"):
        shutil.copy(f, OUT / f.name)
    for script in ("get.sh", "get.ps1"):  # the one line installers the pages point to
        shutil.copy(ROOT / "site" / script, OUT / script)
    shutil.copytree(ROOT / "docs" / "shots", OUT / "shots", ignore=shutil.ignore_patterns("frames"))

    cards = "".join(f'<div class="card">{icon(p)}<h3>{t}</h3><p>{d}</p></div>' for p, t, d in FEATURES)
    say = "".join(f"<li><q>{words}</q><span>{does}</span></li>" for words, does in SAY)
    page("index.html", "Prontus: open source voice control for Mac, Windows and Linux",
         "A free, open source voice and text assistant for Mac, now also on Windows and Linux. English, Hindi and Hinglish. A Skydive alternative.",
         f"""<div class="hero"><h1><span class="kicker">Offline voice control for Mac</span> Say it, and your Mac does it.</h1>
<p class="lead">A free voice assistant for your Mac. It opens, types, searches and clicks for you, and works offline in
English, Hindi and Hinglish. Share your screen to talk in more languages through Google's Gemini Live.</p>
<pre><code>curl -fsSL {URL}get.sh | bash</code></pre>
<p class="note">Paste into Terminal on your Mac. It asks before a large download.</p>
<p>On Windows or Linux? <a href="download.html#windows">Get it here</a>.</p>
<p><a class="button" href="download.html">Download free</a><a class="button quiet" href="#see">See it work</a></p>
<ul class="facts"><li>No subscription</li><li>Everyday commands stay on your Mac</li><li>Asks before risky steps</li><li>Mac, Windows, Linux</li></ul></div>
{traffic()}
<picture><source media="(prefers-color-scheme:dark)" srcset="shots/window-home-dark.png">
<img class="shot" src="shots/window-home.png" width="1600" height="1161" alt="The Prontus main window with a request box, suggestions and recent requests in English and Hinglish"></picture>
<h2>Just say it</h2><ul class="say">{say}</ul>
<h2 id="see">See it work</h2>
<picture><source media="(prefers-reduced-motion:reduce)" srcset="shots/card-day.png">
<img class="shot" id="film" src="shots/demo.gif" width="960" height="640" loading="lazy" alt="Prontus hears youtube pe lofi chalao, ticks off a plan and shows a table of prices, then asks before it clicks Buy now"></picture>
<p><button type="button" class="button quiet" id="pause" hidden>Stop the film</button></p>
<div class="shots">{shot("question", "Asks before it buys", "A card asks: Click Buy now? The buttons are Don't and Do it")}{shot("card-table", "Shows answers as cards", "A card with a table of three shoes, their prices and whether they are in stock")}</div>
<p class="note">Pictures of the real app on a pretend Mac, with made-up data; the cards and the plan are examples. The film is shortened, so it says nothing about speed.</p>
<h2>Start in three steps</h2>
<ol class="steps"><li><b>Paste one line in Terminal</b><pre><code>curl -fsSL {URL}get.sh | bash</code></pre></li><li><b>Allow it</b><p>Switch on Prontus where macOS asks. The installer asks before a large download.</p></li>
<li><b>Talk or type</b><p>Press Control-Option-M and say "open Notes and type hello". Or press Control-Option-Space and type it.</p></li></ol>
<h2>What makes it different</h2><div class="cards">{cards}</div>
<h2 id="compare">How it compares</h2>{compare()}
<p class="note">Skydive's price and features as published on 19 December 2026; check them before you decide. Prontus and Skydive have not been
run side by side. <a href="skydive-alternative.html">More on Skydive</a>. Names belong to their owners, who are not connected with Prontus.</p>
<h2>Pick the right one</h2><ul><li><b>Prontus</b> for quick everyday commands, privacy, Hindi or Hinglish, and no subscription.</li>
<li><b>Skydive</b> for long jobs in visual apps.</li>
<li><b>Apple Voice Control</b> for full hands-free control of the Mac as an accessibility tool.</li></ul>
<div class="end"><h2>Try it on your own Mac</h2><p>Free and open source. Version 0.5, early, so expect rough edges and tell us what it got wrong.</p>
<p><a class="button" href="download.html">Download free</a><a class="button quiet" href="guide.html">Read the guide</a><a class="button quiet" href="{REPO}">GitHub</a></p></div>
<h2>Read more</h2><ul><li><a href="offline-voice-control-mac.html">What works offline</a></li>
<li><a href="hindi-voice-control-mac.html">Commands in Hindi and Hinglish</a></li><li><a href="claude-code-mac-control.html">Let Claude Code use your Mac</a></li></ul>""",
         {"@context": "https://schema.org", "@type": "SoftwareApplication", "name": "Prontus", "applicationCategory": "UtilitiesApplication",
          "operatingSystem": "macOS, Windows, Linux", "softwareVersion": VERSION, "screenshot": URL + "shots/window-home.png", "sameAs": [REPO],
          "description": "Open source, offline first voice and text control for Mac, Windows and Linux in English, Hindi and Hinglish.",
          "featureList": ["Voice control for Mac apps", "Works offline", "Hindi and Hinglish commands", "Local models", "MCP server for AI coding agents"], "url": URL, "downloadUrl": URL + "download.html",
          "license": "https://www.apache.org/licenses/LICENSE-2.0", "offers": {"@type": "Offer", "price": "0", "priceCurrency": "USD"}})

    page("download.html", "Download Prontus: free voice control for Mac, Windows and Linux",
         "Download Prontus, the free, open source voice assistant. One line installs it on a Mac with Apple Silicon, on Windows or on Linux.",
         f"""<h1>Download Prontus</h1>
<p class="lead">Free. On a Mac, open Terminal, paste this line and press Return. <a href="#windows">On Windows or Linux</a>.</p>
<pre><code>curl -fsSL {URL}get.sh | bash</code></pre>
<p>It installs what it needs, builds the app and opens it. It asks before a large download. Then allow Prontus under
System Settings, Privacy &amp; Security, Accessibility. Run the same line again to update. To remove it, keeping your settings:</p>
<pre><code>curl -fsSL {URL}get.sh | bash -s -- --uninstall</code></pre>
<h2 id="windows">Windows and Linux</h2>
<p>New, and tested only on GitHub's Windows and Ubuntu machines, not yet on a person's PC. Voice and models have not been tried there.</p>
{SETUP if INSTALLER else NOT_YET}<pre><code>irm {URL}get.ps1 | iex</code></pre>
<p>Linux, in a terminal:</p><pre><code>curl -fsSL {URL}get.sh | bash</code></pre>
<p>Keys are Ctrl+Alt+Space to type and Ctrl+Alt+M to speak. Not there yet: calendar and reminders, reading text inside pictures, drawing,
screen sharing, and terminal commands on Windows. On Wayland it takes no pictures and Esc does not stop it; use the Stop button.
Please <a href="{REPO}/issues/new/choose">report what breaks</a>.</p>
<h2>Try these first on a Mac</h2>
<p>Type after Control-Option-Space, or speak after Control-Option-M. None of them needs a model.</p>
<div class="table"><table><thead><tr><th>Say</th><th>It does</th></tr></thead><tbody>
<tr><td>notes kholo</td><td>opens Notes</td></tr>
<tr><td>awaaz kam karo</td><td>turns the volume down</td></tr>
<tr><td>neeche scroll karo</td><td>scrolls down</td></tr>
<tr><td>youtube pe arijit singh chalao</td><td>finds Arijit Singh on YouTube</td></tr>
<tr><td>notes kholo aur doodh lana hai likho</td><td>opens Notes and types "doodh lana hai"</td></tr>
<tr><td>chrome mat kholo</td><td>nothing: it understands "don't"</td></tr>
<tr><td>आवाज़ कम करो</td><td>Devanagari works too</td></tr></tbody></table></div>
<h2>On a Mac you need</h2><ul><li>Apple Silicon for local models; Intel Macs run plain commands</li><li>Apple's command line tools; if they are missing, the installer opens Apple's window for them</li>
<li><a href="https://ollama.com/download">Ollama</a>, only if you want a model on your Mac, now or later</li></ul>
<h2>Rather see it first?</h2><p><a href="get.sh">Read the script</a>. Or get the code with git and run the longer setup, which also offers the extras:</p>
<pre><code>git clone {REPO}
cd prontus
./install.sh</code></pre>
<p>Keep that folder, because the app runs from it. The files of each version are on the <a href="{REPO}/releases/latest">releases page</a>. They are not signed by Apple,
so macOS may block <code>Install Prontus.command</code> if you double-click it. Run <code>bash install.sh</code> in Terminal instead.</p>
<p><a class="button quiet" href="guide.html">What to do next</a></p>""")

    text = (ROOT / "docs" / "GUIDE.md").read_text(encoding="utf-8")
    body = markdown.markdown(text, extensions=["tables", "fenced_code", "toc"])
    body = re.sub(r"<table>.*?</table>", lambda m: f'<div class="table">{m[0]}</div>', body, flags=re.S)
    page("guide.html", "Prontus guide: install, voice commands, models and fixes",
         "How to install Prontus, what to say in English, Hindi or Hinglish, how to choose a model, and how to fix problems.", body)

    page("skydive-alternative.html", "Open source Skydive alternative for Mac: Prontus",
         "A free, open source alternative to ChatGPT Skydive for Mac that runs offline and speaks Hindi. An honest side by side, including where Skydive is better.",
         f"""<h1>An open source Skydive alternative for Mac</h1>
<p class="lead">Prontus is free, open source voice control that keeps everyday commands on your Mac. Skydive is stronger at long visual work, so here is both sides.</p>
<div class="table"><table><thead><tr><th></th><th>Skydive</th><th>Prontus</th></tr></thead><tbody>
<tr><th>Plain commands</th><td>cloud model</td><td>no model</td></tr>
<tr><th>Long visual jobs, live video, design apps</th><td>stronger</td><td>weaker: it reads controls and words on screen, and can drag</td></tr>
<tr><th>Which model</th><td>GPT-6.1 Terra</td><td>yours: local, Claude, Gemini, Groq or OpenRouter</td></tr>
<tr><th>Hindi and Hinglish</th><td>not tested by us</td><td>built for it</td></tr>
<tr><th>Runs offline</th><td>no</td><td>yes</td></tr>
<tr><th>Price</th><td>from $100 a month (19 December 2026)</td><td>free, plus any model you pay for</td></tr>
<tr><th>Systems</th><td>macOS, Windows</td><td>macOS; Windows and Linux are new</td></tr></tbody></table></div>
{shot("question", "Prontus stops and asks before it buys something", "A card over the Prontus bar asks: Click Buy now? The buttons are Don't and Do it")}
<h2>Pick Skydive if</h2><p>You want long jobs on visual apps done for you.</p>
<h2>Pick Prontus if</h2><p>You want quick everyday commands, your screen to stay on your Mac (with offline set to true), Hindi or Hinglish, or code you can read and change.
It is version 0.5, so expect rough edges.</p>
<p><a class="button" href="download.html">Download Prontus</a><a class="button quiet" href="{REPO}#how-good-is-it">Measured results</a></p>""")

    page("offline-voice-control-mac.html", "Offline voice control for Mac, with local models | Prontus",
         "Control your Mac by voice without the cloud. What Prontus does offline, which parts still go online, and how much to download.",
         """<h1>Offline voice control for Mac</h1>
<p class="lead">Set <code>offline = true</code> and no model or helper outside your Mac sees anything.</p>
<h2>What stays on your Mac</h2><ul><li>Opening apps, clicking by name, typing, scrolling and sound, handled by plain code</li><li>Speech recognition</li>
<li>Harder requests, answered by a model running in Ollama</li><li>Your history, memory and settings, in <code>~/.prontus</code></li></ul>
""" + shot("window-models", "Choose a model that runs on your Mac. With nobody to help, everything stays there", "The Models page of Prontus with a local model in use and help from outside set to nobody") + """
<h2>What still goes online</h2><p>What you ask for from the internet, such as a web search, the weather or a speed test. Screen sharing is separate and optional:
while it is on, your voice and pictures of the front window go to Google.</p>
<h2>What to download</h2><p>3 to 9 GB for a local model, about 650 MB for speech, and 840 MB more for a second speech model that checks every phrase.</p>
<p><a class="button" href="download.html">Download Prontus</a><a class="button quiet" href="guide.html">Setup guide</a></p>""",
         questions=(("Does voice control work without internet?", "Yes. Plain commands need no model at all, and speech recognition runs on the Mac. Harder requests need a local model in Ollama."),
                    ("Do I need an Apple Silicon Mac?", "For local models, yes. Intel Macs run plain commands, but local models are slow on them.")))

    page("hindi-voice-control-mac.html", "Hindi and Hinglish voice control for Mac | Prontus",
         "Talk to your Mac in Hindi, Hinglish or English. Example commands such as awaaz kam karo and youtube pe lofi chalao, free and open source.",
         """<h1>Hindi and Hinglish voice control for Mac</h1>
<p class="lead">Talk the way you normally do. Prontus understands Hindi and English mixed in one sentence.</p>
""" + shot("icon", "Asked in Hinglish, answered in Hinglish", "The small Prontus icon with a tick, beside the request youtube pe lofi chalao and the answer YouTube pe lofi dhundh diya") + """
<h2>Things to say</h2><div class="table"><table><thead><tr><th>Say</th><th>What happens</th></tr></thead><tbody>
<tr><td>awaaz kam karo</td><td>turns the volume down</td></tr>
<tr><td>youtube pe lofi chalao</td><td>plays lofi on YouTube</td></tr>
<tr><td>chrome kholo</td><td>opens Chrome</td></tr>
<tr><td>notes kholo aur doodh lana hai likho</td><td>opens Notes and types the reminder to get milk</td></tr>
<tr><td>neeche scroll karo</td><td>scrolls down</td></tr>
<tr><td>chrome mat kholo</td><td>does not open Chrome</td></tr>
<tr><td>is page pe refund ke baare mein kya likha hai</td><td>tells you what the page says about refunds (needs a model)</td></tr></tbody></table></div>
""" + shot("card-day", "\u201caaj ka plan kya hai\u201d", "The request aaj ka plan kya hai in the Prontus bar, and a card with four calendar entries") + """
<p>If it mishears you, set the language with <code>prontus language hindi</code> and teach it your voice by saying "learn my voice".</p>
<p><a class="button" href="download.html">Download Prontus</a><a class="button quiet" href="guide.html">All commands and settings</a></p>""",
         questions=(("Is there a free Hindi voice assistant for Mac?", "Prontus is free and open source, and takes commands in Hindi, Hinglish and English."),
                    ("Can I mix Hindi and English?", "Yes, in the same sentence.")))

    page("claude-code-mac-control.html", "Let Claude Code control your Mac with the Prontus MCP server",
         "Add Prontus to Claude Code, Claude desktop, Codex, Gemini CLI, Copilot or Cursor as an MCP server, so they can act in Mac apps. Risky steps still ask you.",
         f"""<h1>Mac control for Claude Code and other agents</h1>
<p class="lead">Prontus is also an MCP server. It gives Claude Code, Claude desktop, Codex, Gemini CLI, Copilot and Cursor a way to act in the apps on your Mac.</p>
<h2>Set it up</h2><p>Install Prontus, then run:</p><pre><code>prontus connect</code></pre>
<p>It uses each app's own command where there is one, and backs up a settings file before editing it.</p>
<h2>What your agent gets</h2><ul><li><code>do</code> for one plain command</li><li><code>look</code> to read what it needs from the screen</li><li><code>act</code> to run several steps in one call</li></ul>
<p>Paying, deleting and sending still ask for your yes, and passwords are never typed.</p>
<p><a class="button" href="download.html">Download Prontus</a><a class="button quiet" href="{REPO}/tree/main/integrations/claude-plugin">Claude Code plugin</a></p>""")

    page("faq.html", "Prontus questions: price, privacy, offline use and safety",
         "Answers about Prontus, the open source voice assistant for Mac: what it costs, what it sends, whether it works offline and what it asks before doing.",
         """<h1>Questions about Prontus</h1>""",
         questions=(("Which languages does it understand?", "Everyday commands in English, Hindi and Hinglish work with no model. While you share your screen you talk through Google's Gemini Live, which Google lists as supporting 70 languages; we have not tested Prontus in the others. Sharing needs your own free Gemini key and sends your voice and the window to Google."),
                    ("What does Prontus cost?", "Nothing. It is open source under Apache-2.0. If you connect a paid model, that provider charges you."),
                    ("Does it send my screen anywhere?", "With offline set to true, no. Otherwise the text of the front window can go to the model you chose, and while you share your screen your voice and pictures of the window go to Google."),
                    ("Is it safe to let it click and type?", "It asks before paying, deleting, installing, running a command, or sending something you did not tell it to send, and Esc twice stops it. It is early software, so keep banking, health and company secrets away from it for now."),
                    ("Does it run on Windows or Linux?", "Yes, as a new version tested only on GitHub's Windows and Ubuntu machines. Voice and models have not been tried there, and it has no calendar, screen sharing or drawing yet."),
                    ("How accurate is it?", "On 24 December 2026 it got 167 of 174 everyday test requests right on a 16 GB Apple Silicon Mac, with a small local model and Claude Haiku helping. The test is our own, so expect less on requests nobody thought of."),
                    ("Can it replace Apple Voice Control?", "It is a different tool: you ask for a result in your own words, and it also takes Hindi and Hinglish. Apple Voice Control is built into macOS and is the mature choice for full accessibility control.")))

    (OUT / f"{INDEXNOW}.txt").write_text(INDEXNOW)
    (OUT / "llms.txt").write_text("# Prontus\n\n> Free, open source (Apache-2.0) voice and text control for the Mac, with new versions for Windows and Linux. Offline first in English, Hindi and Hinglish; more languages while sharing the screen, through Gemini Live. Version 0.5.\n\n"
                                  + "".join(f"- [{t}]({URL}{p})\n" for p, t in [("download.html", "Download"), ("guide.html", "Guide"), *PAGES])
                                  + f"- [Source code]({REPO})\n")

    today = datetime.date.today().isoformat()
    names = ("", "download.html", "guide.html", *(n for n, _ in PAGES))
    urls = "".join(f"<url><loc>{URL}{p}</loc><lastmod>{today}</lastmod></url>" for p in names)
    (OUT / "sitemap.txt").write_text("".join(f"{URL}{p}\n" for p in names))  # for when Search Console cannot read the XML one
    (OUT / "sitemap.xml").write_text(f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>')


if __name__ == "__main__":
    build()
