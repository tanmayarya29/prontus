# Changelog

Versions follow [Semantic Versioning](https://semver.org). Before 1.0, a minor version may change how things work.

## Unreleased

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
