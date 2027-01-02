# Using Prontus

Version 0.5. It is early software that clicks and types on your Mac, so keep banking, health and company secrets away from it for now.

This guide is written for the Mac. On a PC, start with [Windows and Linux](#windows-and-linux).

## Before you install

| Need | Why |
|---|---|
| A Mac with Apple Silicon | Intel Macs run plain commands, but local models are slow |
| Apple's command line tools | build the app; the installer opens Apple's window for them if they are missing |
| [Ollama](https://ollama.com/download), opened once | only for a model on your Mac |
| Space for downloads | 3 to 9 GB for a local model, about 650 MB for speech, 840 MB more for the second speech model |

## Install

Paste this into Terminal:

```sh
curl -fsSL https://tanmayarya29.github.io/prontus/get.sh | bash
```

This is the short setup: the app, and a question before each large download. The extras stay off. The code goes to
`~/.local/share/prontus`; run `./install.sh` there when you want the extras.

For every question from the start, clone the repository instead:

```sh
git clone https://github.com/tanmayarya29/prontus && cd prontus
./install.sh
```

That asks before each large download. `./install.sh --yes` takes the recommended answer to every question, which includes
turning on terminal commands (each still needs your yes), connecting your other AI apps, allowing Shortcuts and scripts, adding
agents and MCP servers to Claude Code, and, if Claude Code is installed, letting Claude help with hard requests.

The `prontus` command runs from the folder it was installed from, so keep that folder.

## Windows and Linux

New, and tested only on GitHub's Windows and Ubuntu machines. Voice, models and Wayland have not been tried on them.

Windows: an installer is coming with the next release. It will not be signed yet, so SmartScreen will warn: choose More info,
then Run anyway. You will remove it under Settings, Apps, and your settings are kept.

Today, install the command line version in PowerShell:

```powershell
irm https://tanmayarya29.github.io/prontus/get.ps1 | iex
```

Linux: the same line as the Mac above.

Open Prontus from the Start menu or your apps, press `Ctrl+Alt+Space` and type `open Notepad and type hello` (on Linux, use your editor's
name). `Ctrl+Alt+M` is the microphone. If something does not work in the command line version or on Linux, run `prontus doctor`.

Not there yet: calendar and reminders, reading text inside pictures, drawing and the flying arrow, screen sharing, and on Windows terminal
commands. On Wayland it presses controls by name only, takes no pictures, and Esc does not stop it (use the Stop button).

To remove the command line version, keeping your settings, on Windows:

```powershell
& ([scriptblock]::Create((irm https://tanmayarya29.github.io/prontus/get.ps1))) -Uninstall
```

On Linux, use the uninstall line below.

## First run

1. Open Prontus from your Applications folder. It sits in the menu bar.
2. Allow it under **System Settings > Privacy & Security > Accessibility** (macOS 27 calls this Device Control and Data Access).
   Microphone and Screen Recording are asked for when you first use voice or screen sharing.
3. Press Control-Option-Space and type `open Notes and type hello`.
4. If something does not work, run `prontus doctor`.

The app also walks you through first-run setup and has its own **Guide** page.

## Keys

| Keys | Does |
|---|---|
| Control-Option-Space | show or hide the bar |
| Control-Option-M | microphone on or off |
| Control-Option-. or Esc twice | stop |

Add your own with `prontus keys "ctrl+alt+n" "open Notes"`.

## Things to say

| Want | Say |
|---|---|
| Open and type | `open Notes and type buy milk` |
| Sound | `awaaz kam karo` |
| Video | `youtube pe lofi chalao` |
| A reply | `reply that Friday works` (needs a model) |
| Ask about the page | `is page pe refund ke baare mein kya likha hai` (needs a model) |
| Teach it a phrase | `when I say good night, lock the screen` |
| Correct it | `no, I meant Slack` |
| Remember something | `remember that my manager is Priya` |
| Share your screen (needs your own Gemini key) | `share my screen`, then `stop sharing`. It stays on until you do (`live_always`) |

## What it does next, and what it opened

**Your next step.** When you have asked for one thing after another three times or more, Prontus offers the second after the first, on a
card that stays for 12 seconds. Say `haan` or `yes`, or pick it. It never runs by itself, and only offers to open an app or a website.
Pass it by twice and it stops offering that one until you ask for it yourself. No model is used, and `history = false` turns it off.

**What it opened.** Say `what have you opened` (or `this week`, or `kya khola`), or run `prontus usage --days 7`. It lists apps and website
names with how often, from the history kept on your Mac (the latest 500 requests). It counts what Prontus opened, not what you opened
yourself.

It asks before paying, deleting, or sending something you did not tell it to send. For deleting and paying, name it: `yes, delete it`.

## Choosing who does the thinking

Most everyday commands need no model. For the rest:

| Command | What it does |
|---|---|
| `prontus models` | free models, and which fit this Mac |
| `prontus use local` | a model on your Mac |
| `prontus use gemini` or `prontus use openai` | your own API key, with no model to download (OpenAI bills each use) |
| `prontus use claude` | your own Claude plan, through Claude Code |
| `prontus helper claude` | Claude only for hard requests |
| `prontus helper none` | no helper |

Settings are in `~/.prontus/config.toml`. Set `offline = true` and no model or helper outside your Mac sees anything; web searches, weather and speed tests you ask for still go online. Otherwise the text of the front window
can go to the model you chose, and while you share your screen your voice and pictures of the window go to Google.

## Other ways in

| Command | What it does |
|---|---|
| `prontus do "take a screenshot"` | one request from the terminal |
| `prontus phone` | use your Mac from your phone |
| `prontus connect` | let Claude, Codex, Gemini CLI, Copilot and Cursor use it |
| `prontus scripts on` | let Apple Shortcuts, Siri and your scripts send requests |
| `prontus skills --add file.toml` | teach it an app |
| `prontus app --login on` | start when you log in |

## When something is wrong

| Problem | Try |
|---|---|
| It does not click or type | `prontus doctor`, then check Accessibility. After the app is rebuilt, macOS asks again |
| The local model does not answer | open the Ollama app, then `prontus models` |
| It mishears you | `prontus mic`, `prontus language hindi` (or `english`, `both`), then say `learn my voice` |
| It did the wrong thing | say `no, I meant ...`, and please [report the request](https://github.com/tanmayarya29/prontus/issues/new/choose) |

`prontus test --quick` shows what it understands without a model. It uses made-up screens and touches nothing on your Mac.

## Update

If you installed with one line, run it again:

```sh
curl -fsSL https://tanmayarya29.github.io/prontus/get.sh | bash
```

If you cloned the repository:

```sh
git pull && ./install.sh
```

## Uninstall

```sh
curl -fsSL https://tanmayarya29.github.io/prontus/get.sh | bash -s -- --uninstall
```

It quits Prontus and removes the app, the command, start at login and the code it downloaded. If you cloned the repository instead,
move your clone to the Trash yourself.

`~/.prontus` holds your settings, history, memory and downloads; delete it only if
you no longer want them. If you connected other AI apps or ran the Claude Code setup, remove the `prontus` entry from their MCP
settings (for Claude Code: `claude mcp remove --scope user prontus`). Any keys you saved are in Keychain Access.
