#!/bin/bash
# Install Prontus on a Mac or on Linux with one line, and update it by running the same line again (Windows: get.ps1):
#   curl -fsSL https://tanmayarya29.github.io/prontus/get.sh | bash
# It puts the code in ~/.local/share/prontus and runs the short install there. For every option:
#   curl -fsSL https://tanmayarya29.github.io/prontus/get.sh | bash -s -- --full
# To remove it, keeping your settings:
#   curl -fsSL https://tanmayarya29.github.io/prontus/get.sh | bash -s -- --uninstall
set -euo pipefail

ours() { [ ! -d "$1/.git" ] && grep -qx 'name = "prontus"' "$1/pyproject.toml" 2>/dev/null; } # code this script put there

uninstall() {
  local dir="$HOME/.local/share/prontus" app="$HOME/Applications/Prontus.app"
  PATH="$PATH:$HOME/.local/bin" # where uv goes
  pkill -f "bin/prontus up" 2>/dev/null && sleep 1 || true
  pkill -f "Applications/Prontus.app/Contents/MacOS/Prontus" 2>/dev/null || true
  rm -f "$HOME/Library/LaunchAgents/dev.prontus.app.plist" # start at login
  if command -v uv >/dev/null; then uv tool uninstall prontus >/dev/null 2>&1 || true; fi
  if command -v claude >/dev/null; then (cd "$HOME" && claude mcp remove --scope user prontus >/dev/null 2>&1) || true; fi
  if [ "$(defaults read "$app/Contents/Info" CFBundleIdentifier 2>/dev/null || true)" = dev.prontus.app ]; then rm -rf "$app"; fi
  if ours "$dir"; then rm -rf "$dir"; fi
  echo "Prontus is removed."
  if [ -d "$HOME/.prontus" ]; then
    echo "Your settings, history and downloads are still in ~/.prontus. To delete them too: rm -rf ~/.prontus"
  fi
  echo "If you connected other AI apps to it, remove the prontus entry from their MCP settings. Saved keys are in Keychain Access."
}

linux_uninstall() {
  local dir="$HOME/.local/share/prontus"
  PATH="$PATH:$HOME/.local/bin"
  pkill -f "bin/prontus up" 2>/dev/null || true
  rm -f "${XDG_CONFIG_HOME:-$HOME/.config}/autostart/prontus.desktop" "${XDG_DATA_HOME:-$HOME/.local/share}/applications/prontus.desktop"
  if command -v uv >/dev/null; then uv tool uninstall prontus >/dev/null 2>&1 || true; fi
  if ours "$dir"; then rm -rf "$dir"; fi
  echo "Prontus is removed."
  if [ -d "$HOME/.prontus" ]; then
    echo "Your settings, history and downloads are still in ~/.prontus. To delete them too: rm -rf ~/.prontus"
  fi
}

linux_install() {
  PATH="$PATH:$HOME/.local/bin"
  if ! command -v uv >/dev/null; then
    echo "Installing uv, which Prontus needs, from https://astral.sh/uv"
    curl -LsSf https://astral.sh/uv/install.sh | sh
  fi
  uv tool install --force --python 3.13 "$1[desktop,voice,mcp,phone]"
  local bin apps="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
  bin="$(uv tool dir --bin)/prontus"
  uv tool update-shell >/dev/null 2>&1 || true
  mkdir -p "$apps"
  printf '[Desktop Entry]\nType=Application\nName=Prontus\nComment=Say it, and your computer does it\nExec="%s" up\nTerminal=false\nCategories=Utility;\n' "$bin" >"$apps/prontus.desktop"
  if [ ! -e "$HOME/.prontus/config.toml" ]; then
    "$bin" init --planner none --language both
    echo "Everyday commands need no model. For harder requests, install Ollama from https://ollama.com and run: prontus use local"
  fi
  command -v zenity >/dev/null || command -v kdialog >/dev/null || echo "Install zenity (or kdialog), so it can ask before it sends or deletes."
  "$bin" doctor || true
  echo "Ready. Start Prontus from your apps, or run: prontus up"
}

main() { # everything is in here, so a download that stops half way runs nothing
  local ref="${PRONTUS_REF:-main}" dir="$HOME/.local/share/prontus" mode=--quick
  [ "${1:-}" = --full ] && mode=""
  local system
  system="$(uname)"
  case "$system" in Darwin | Linux) ;; *) echo "On Windows, use get.ps1 instead: see the download page."; exit 1 ;; esac
  if [ "${1:-}" = --uninstall ]; then
    if [ "$system" = Linux ]; then linux_uninstall; else uninstall; fi
    return
  fi
  if [ -e "$dir" ] && ! ours "$dir"; then
    echo "$dir is there already and this did not put it there. Move it away, then run this again."; exit 1
  fi

  work="$(mktemp -d)" # not local: it is removed when the script ends
  trap 'rm -rf "$work"' EXIT
  echo "Getting Prontus..."
  curl -fsSL "https://codeload.github.com/tanmayarya29/prontus/tar.gz/$ref" -o "$work/prontus.tar.gz"
  mkdir "$work/new"
  tar -xzf "$work/prontus.tar.gz" -C "$work/new" --strip-components 1
  [ -f "$work/new/install.sh" ] || { echo "That download is not complete. Run this again."; exit 1; }
  mkdir -p "$(dirname "$dir")"
  if [ -d "$dir" ]; then mv "$dir" "$work/old"; fi
  mv "$work/new" "$dir"

  if [ "$system" = Linux ]; then linux_install "$dir"; return; fi
  cd "$dir"
  # Piped into bash, this script is on standard input, so questions are answered from the keyboard instead.
  if (exec </dev/tty) 2>/dev/null; then bash install.sh $mode </dev/tty; else bash install.sh $mode </dev/null; fi
}

main "$@"
