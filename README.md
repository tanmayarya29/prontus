<p align="center"><img src="docs/icon.png" width="120" alt=""></p>
<h1 align="center">Prontus</h1>
<p align="center"><b>Say it, and your Mac does it.</b> Open source and offline first, with new <a href="#windows-and-linux-new-not-yet-tried-on-a-persons-pc">Windows and Linux</a> versions. English, Hindi and Hinglish work offline; share your screen to talk in more languages through Google's Gemini Live.</p>
<p align="center"><a href="https://tanmayarya29.github.io/prontus/">Website</a> · <a href="https://tanmayarya29.github.io/prontus/download.html">Download</a> · <a href="https://tanmayarya29.github.io/prontus/guide.html">Guide</a> · <a href="https://tanmayarya29.github.io/prontus/skydive-alternative.html">Skydive alternative</a> · <a href="https://tanmayarya29.github.io/prontus/offline-voice-control-mac.html">Offline voice control</a> · <a href="https://tanmayarya29.github.io/prontus/hindi-voice-control-mac.html">Hindi and Hinglish</a></p>
<p align="center">
  <a href="https://github.com/tanmayarya29/prontus/actions/workflows/ci.yml"><img src="https://github.com/tanmayarya29/prontus/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/licence-Apache--2.0-0b7a77" alt="Apache 2.0"></a>
  <a href="https://www.opensourcealternatives.to"><img src="https://www.opensourcealternatives.to/badge-osa.svg" alt="As seen on Open Source Alternatives" height="20"></a>
</p>

| Git clones | Unique cloners | Page views | Unique visitors |
|:-:|:-:|:-:|:-:|
| **1,799** | **337** | **75** | **16** |

<sub>GitHub's traffic figures for 26 December 2026 to 1 January 2027. Clones include automated ones, such as our own test runs, so they are not a count of users.</sub>

**Try it now** (Apple Silicon Mac): paste this into Terminal. [What it does](#install). On a PC, see [Windows and Linux](#windows-and-linux-new-not-yet-tried-on-a-persons-pc).

```sh
curl -fsSL https://tanmayarya29.github.io/prontus/get.sh | bash
```

![The main window, with a request box and recent requests in English and Hinglish](docs/shots/window-home.png)

## See it
<p align="center"><img src="docs/shots/demo.gif" width="760" alt="Prontus hears “youtube pe lofi chalao” and says it is done, ticks off a plan and shows a table of prices, then asks before it clicks Buy now"></p>

| Asks before it buys | Shows answers as cards |
|---|---|
| ![A question card over the bar: Click Buy now? with the buttons Don't and Do it](docs/shots/question.png) | ![A card with a table of three shoes, their prices and whether they are in stock](docs/shots/card-table.png) |
| **Your day, asked in Hinglish** | **Dark mode** |
| ![The request aaj ka plan kya hai, and a card with four calendar entries](docs/shots/card-day.png) | ![The main window in dark mode](docs/shots/window-home-dark.png) |

These are pictures of the real app, taken by [a workflow](.github/workflows/shots.yml) on a pretend Mac with made-up data; the cards and the plan are examples, not a model's answers. The film is shortened, so it says nothing about speed.

> "open Notes and type buy milk" · "awaaz kam karo" · "youtube pe lofi chalao" · "reply that Friday works" · "is page pe refund ke baare mein kya likha hai"
>
> The first three need no model. The last two do.

Tools like OpenAI's Skydive send your screen to the cloud for every request. Prontus bets that **the fastest model call is the one you never
make**. Most everyday commands run in about a millisecond of thinking, with no model at all. The rest go to a small model on your Mac, and
only if you allow it, hard ones go to Claude or a free cloud model.

**Version 0.5, early.** It works on the author's Mac. Expect rough edges, and please [tell us what it got wrong](../../issues/new/choose).

## What it does
- **Acts:** opens apps, clicks by name, types, searches, scrolls, sound, music, Wi-Fi, timers, calendar, reminders, folders, terminal.
- **Understands:** English, Hindi and Hinglish mixed freely with no model (other typed languages go to your model, which is asked to answer in kind), typos ("opun notes"), "don't" and "mat", and follow-ups ("no, the red one").
- **Learns:** "when I say good night, lock the screen" · "no, I meant Slack" · thumbs down. It reads each app's menus, so it knows their shortcuts.
- **Finishes long jobs:** it writes a plan, ticks it off on a card, reads several web pages at once, and stops to ask when it needs you.
- **Shows answers as cards:** tables, checklists, drafts, figures, live timers, your day. Copy them, save them in Notes, or add them to Reminders.
- **Listens:** offline speech, whispers too, with a second model that checks every phrase. It acts on what it hears; a switch in Settings makes it ignore other people talking.
- **Asks first** before it sends, deletes, buys, installs or runs a command. You can say yes by voice; for deleting and paying you have to name it: "yes, delete it".
- **Shows you:** the arrow of its logo flies to every step, and turns into a text cursor, a wheel or a tick as it works. Your mouse stays where it is. Esc twice stops it.
- **Sees what happens:** while a task runs it looks at the window several times a second, on your Mac. It notices when a page has finished loading, when
  a click did nothing, and messages that vanish again. In drawing apps it reads the words in the picture as well.
- **Begins while you talk:** at the first pause it opens and looks up what you have asked for so far. Anything that changes something waits until you are done.
- **Draws to explain:** arrows, ovals, underlines and a spotlight over the screen, as if by hand.
- **Share your screen and talk:** say "share my screen". It sees the front window once a second, hears you all the time, answers aloud, draws on the
  screen and does things when you ask. Uses Gemini Live with your own key, asks before the first time, and a sign with a Stop button stays on top.
  Google lists 70 languages for Gemini Live, so talking is not held to three here. We have not tested Prontus in the others.
- **Draws in your own app:** "draw a car" moves the pencil of the app in front along the outlines. An app without a pencil gets the picture pasted in.
  It looks whether the drawing really arrived before it says so.
- **Keeps an eye on the screen:** "what did that error say?" works after the message is gone, and "tell me when the download is finished" watches that
  window, also behind others. This Mac's own text recognition does it: ten minutes in memory, nothing saved, password apps and private windows left out.
- **Designs:** in Figma, Illustrator, Penpot, Affinity and Inkscape a whole screen or poster goes in as editable layers. It looks at the result before it says done.
- **Learns how you say things:** what it mishears twice in the same way it puts right from then on. For a phrase that stays unclear it can ask Gemini, if you allow that.
- **Knows your voice:** say "learn my voice" and read eight sentences. From then on it ignores other people, songs and videos, and only you can say yes
  to a question. The voice stays on your Mac as numbers, never as sound. While the screen is locked the microphone is off.
- **Lends its hands** to Claude Code, Claude desktop, Codex, Gemini CLI, Copilot and Cursor over MCP.

## How good is it?
`prontus test` runs 174 everyday requests through the whole app, on made-up screens. On a 16 GB Apple Silicon Mac, 24 December 2026, with
`qwen3.5:4b` and Claude Haiku helping, it got **167 right**: all 128 that need no model, and 39 of 46 that do, at 1.7 s for a typical one. We
wrote the test and fixed what earlier runs got wrong, so expect less on requests nobody thought of. Run it yourself, and send us the misses.
With Claude Haiku alone (`--model claude-code`, 25 December) it was 167 and 169 in two runs, at 2.1 s.

`prontus test --long` runs 25 longer jobs on screens that change: forms that complain, lists with more pages, carts, two apps at once. A job
counts only if the right thing is there at the end. With Claude Haiku alone it finished 22 of 25 and then 20 of 25
(25 December, 2 to 87 s each). The five hardest were added that day; before, it was 17 of 20.

`prontus test --voice` lets the Mac's own Indian voices speak 20 requests. On battery in Low Power Mode: 15 heard exactly right, 11 words in a hundred
wrong, and 0.9 s from the last sound to the finished request. While you pause it already reads the window, and lets the model begin once the
words are known. Nothing is done before you have finished. Switch that off with `think_ahead = false`.

| | Skydive | Prontus |
|---|---|---|
| Plain commands | cloud model | no model |
| Long visual jobs, live video, design apps | **strong** | weak: it reads controls, watches the window while it works, reads the words in drawings, and can drag |
| Which model | GPT-6.1 Terra | yours: local, Claude, Gemini, Groq, OpenRouter. If one stalls, the next one answers |
| Hindi and Hinglish | not tested by us | built for it |
| Talking with your screen shared | yes | yes, with Gemini Live and your own free key |
| Runs offline | no | yes |
| Price | from $100 a month, about 5 hours a week (19 December 2026) | free, plus whatever model you choose |
| Systems | macOS, Windows | macOS; Windows and Linux are new |

Sources and dates: [docs/RESEARCH.md](docs/RESEARCH.md). Not affiliated with OpenAI or Anthropic.

## Install
On an Apple Silicon Mac, paste this into Terminal:

```sh
curl -fsSL https://tanmayarya29.github.io/prontus/get.sh | bash
```

It installs what it needs, builds the app and opens it, and asks before a large download. Switch on Prontus where macOS asks for it, and
try "open Notes and type hello". Everyday commands need no model; add one later with `prontus use local`
(needs [Ollama](https://ollama.com/download)). Run the same line again to update.

**No model to download?** Run `prontus use gemini` or `prontus use openai` and paste your own API key, or do the same under
Models in the window. The key is kept in your Mac's Keychain, and the text of the front window (sometimes a picture of it)
goes to that company. A ChatGPT or Gemini subscription is not an API key. Talking with your screen shared needs Gemini or a
model on your Mac; the microphone still uses the speech model on your Mac.

Not for you? One line removes it and keeps your settings:

```sh
curl -fsSL https://tanmayarya29.github.io/prontus/get.sh | bash -s -- --uninstall
```

**Try these first**, typed after Control-Option-Space or spoken after Control-Option-M. None of them needs a model:

| Say | It does |
|---|---|
| `notes kholo` | opens Notes |
| `awaaz kam karo` | turns the volume down |
| `neeche scroll karo` | scrolls down |
| `youtube pe arijit singh chalao` | finds Arijit Singh on YouTube |
| `notes kholo aur doodh lana hai likho` | opens Notes and types "doodh lana hai" |
| `chrome mat kholo` | nothing: it understands "don't" |
| `आवाज़ कम करो` | Devanagari works too |

Prefer to read first? The script is [site/get.sh](site/get.sh). Or clone the repository and run `./install.sh`, which also offers the
extras: terminal commands, your other AI apps, Shortcuts.

**[The user guide](docs/GUIDE.md)** covers first run, what to say, choosing a model, fixing problems and uninstalling.

| Keys | Does |
|---|---|
| Control-Option-Space | show the bar |
| Control-Option-M | microphone |
| Esc twice | stop |

## Windows and Linux (new, not yet tried on a person's PC)
Windows: an installer is coming with the next release. It will not be signed yet, so SmartScreen will warn: choose **More info**,
then **Run anyway**.

Today, install the command line version in PowerShell:

```powershell
irm https://tanmayarya29.github.io/prontus/get.ps1 | iex
```

Linux uses the same line as the Mac. The same commands, models, safety rules and main window work. Keys are `Ctrl+Alt+Space` and
`Ctrl+Alt+M`. It is tested on GitHub's Windows and Ubuntu machines only, so please [report what breaks](../../issues/new/choose).

Voice and local or cloud models have not been tried on Windows or Linux at all, and neither has a Wayland session. Not there yet:
calendar and reminders, reading text inside pictures, drawing and the flying arrow, screen sharing, and on Windows terminal commands.
A PC also asks before typing into the Start menu or a file manager's address bar, and files it writes get `.txt` added unless they are
plain text, so that nothing it wrote can run on a double-click. On Wayland it presses controls by name only, takes no pictures, and Esc does not
stop it (use the Stop button).

## Private by design
Requests, history, memory and what it learned stay in `~/.prontus`, readable only by you. With `offline = true` no model or helper outside your Mac sees anything. What you ask for from the internet, such as a web search, the weather or a speed test, still goes online.
Screen sharing, once you agree to it, stays on whenever Prontus runs until you say "stop sharing" (`live_always = false` changes that). While you share your screen, your voice and pictures of the front window go to Google, and on its free plan Google may use them. If you allow a helper such as Claude, the text of the front window goes to it for hard requests and very busy windows. Passwords are never
typed, and password managers are never read. More in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and [SECURITY.md](SECURITY.md).

## Make it yours
A skill is a few lines of TOML:

```toml
name = "Linear"
app = "Linear"
[[command]]
say = ["new issue {title}"]
steps = [["open", "Linear"], ["press", "c"], ["type", "{title}"]]
```

`prontus skills --add linear.toml`. In Claude Code, `/plugin marketplace add tanmayarya29/prontus` adds the
[Prontus plugin](integrations/claude-plugin). Other commands: `prontus models`, `prontus helper claude`, `prontus connect`, `prontus phone` (use your Mac from
your phone), `prontus terminal on`, `prontus doctor`.

## Help
The best contribution is one request it got wrong. [CONTRIBUTING.md](CONTRIBUTING.md) has the rest, and [docs/ROADMAP.md](docs/ROADMAP.md) says what
is next. Apache-2.0.
