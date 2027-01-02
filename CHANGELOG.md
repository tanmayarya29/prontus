# Changelog

Versions follow [Semantic Versioning](https://semver.org). Before 1.0, a minor version may change how things work.

## Unreleased

- The model on your Mac answers again. It refused requests with error 500 or "exceeds the available context size", and a small model now
  stays loaded when memory is tight.
- A request ends while quieter talk carries on across the room, and the microphone that removes your Mac's own sound is tried again after
  it failed. Talk that is loud at the microphone still holds it up.

## 0.5.0

- Windows has a native app with an installer: [Prontus-Setup.exe](https://github.com/tanmayarya29/prontus/releases/latest/download/Prontus-Setup.exe). It has a blurred bar, a tray icon, jump list,
  Windows notifications, shortcuts registered with Windows and its own question dialog, and it stops when you lock the screen.
  Nothing else has to be installed. It runs the same engine and safety rules as the Mac.
- The installer is not signed yet, so Windows SmartScreen warns: choose More info, then Run anyway.
- Tried on GitHub's Windows machines only, not yet on a person's PC.
- A review of how it looks and works: typed words and keyboard focus survive a redraw of the window, VoiceOver and Narrator
  read the yes or no question, text contrast is higher, and the Windows bar sits above the taskbar and answers can be copied.
- Windows and Linux no longer show switches for things only the Mac does.
- Mac: no pill at the top of the screen while the screen is shared, and the small icon steps aside when the pointer first
  reaches it. Say "stop sharing", or use Live Talk in the menu bar, to stop.

## 0.4.0

First release with Windows and Linux. It also includes 0.3.1, which was not released on its own: one-line uninstall, clearer messages without a model and more Hinglish.

- Windows and Linux: the same engine, safety rules, commands and main window, with a bar of its own. New and only tested on GitHub's machines.
- Quicker to answer a hard request, and volume or a timer can be asked for while a long task runs.
- Better Hinglish: "raat 2 baje" is 2 am, and dictated or sent text keeps words such as "mujhe".
- The streaming ear no longer drops the end of the last word.
- Mac: more built-in commands for Calendar, Cursor, GitHub, Gmail, Messages, Notion, Spotify and Terminal, and a smaller floating bar.
- Safety problems found in a review are fixed.

**Install**

- Mac: `curl -fsSL https://tanmayarya29.github.io/prontus/get.sh | bash`
- Windows, in PowerShell: `irm https://tanmayarya29.github.io/prontus/get.ps1 | iex`
- Linux: the same line as the Mac.

The Windows and Linux versions have only run on GitHub's machines, not on a person's PC, and voice and models are untried there.
The Mac app is not signed or notarised by Apple.

## 0.3.1

- Remove it with one line: `curl -fsSL https://tanmayarya29.github.io/prontus/get.sh | bash -s -- --uninstall`. Settings are kept.
- The README and download page list Hindi and Hinglish commands to try first.
- The README and website say that screen sharing, through Gemini Live, is not limited to three languages.
- A typed request in another language asks the model to answer in that language, not in English.
- Without a model, a harder request says it needs one, and where to add it.
- Settings say that weather, searches and speed tests you ask for still go online when offline.
- More Hinglish works without a model: "date kya hai", "aaj konsa din hai", "timer lagao 5 minute ka".
- Not signed or notarised by Apple, so macOS may block `Install Prontus.command` if you double-click it. Run `bash install.sh` in Terminal instead.

## 0.3.0

- On a Mac with no model, the setup page says so and offers one, and no longer waits for it.
- The short setup listens for English and Hindi, also when you download the speech model later.
- Claude Code users can add the plugin with `/plugin marketplace add tanmayarya29/prontus`.
- Install with one line: `curl -fsSL https://tanmayarya29.github.io/prontus/get.sh | bash`. Run it again to update.
- A short setup (`./install.sh --quick`) that only asks before a large download. No model is needed to start.
- The installer gets uv itself, and asks for Apple's command line tools up front when they are missing.

## 0.2.0

- First-run setup, and a Guide page in the app.
- Web tasks check each step and try another way when one does not work.
- It asks before it trashes or removes anything, and never presses a button twice when the first press showed nothing.
- More safety checks on long tasks.
- It says when it draws an original character instead of someone else's.
- Better at telling whether something takes one click or two.
- Fixed: saving the "Knows you" page no longer erases what it had saved.

**Downloads**

- `Prontus-0.2.0-mac.zip`: unzip, keep the folder (the app runs from it), open Terminal in it and run `bash install.sh`.
- `prontus-0.2.0-py3-none-any.whl`: for people who manage Python tools themselves.
- `SHA256SUMS`: check a download with `shasum -a 256 -c SHA256SUMS --ignore-missing`.

Early software that clicks and types on your Mac. It is not signed or notarised by Apple, so macOS may block
`Install Prontus.command` if you double-click it. Running `bash install.sh` in Terminal is the simplest way.

## 0.1.0

First public release, installed from the source.
