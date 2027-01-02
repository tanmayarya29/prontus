#!/bin/bash
# Install Prontus on this Mac. Asks before every large download. Safe to run again.
#   ./install.sh --yes     takes the recommended answer to every question (offline model, voice, Claude Code setup)
#   ./install.sh --quick   the short way: the command and the app, asking only before a large download. Extras stay off.
set -euo pipefail
cd "$(dirname "$0")"
yes=""; quick=""
for arg in "$@"; do
  case "$arg" in --yes) yes=1 ;; --quick) quick=1 ;; esac
done
exec > >(tee install.log) 2>&1  # kept in this folder, so a failed install can be looked at

say() { printf '\n\033[1m%s\033[0m\n' "$1"; }
ask() { local a; [ -n "$yes" ] && { echo "$1 Yes"; return 0; }; read -r -p "$1 [Y/n] " a || a=n; [[ ! "$a" =~ ^[Nn] ]]; }

[ "$(uname)" = Darwin ] || { echo "Prontus runs on macOS for now."; exit 1; }
[ "$(uname -m)" = arm64 ] || echo "This is an Intel Mac. Commands will work, but local models will be slow."

if pgrep -f "ollama pull" >/dev/null || pgrep -f "bin/jhat " >/dev/null; then
  echo "The earlier install is still running. Let that window finish, then run this again."; exit 1
fi
# The app is built on this Mac, which needs Apple's command line tools.
if ! xcode-select -p >/dev/null 2>&1; then
  xcode-select --install >/dev/null 2>&1 || true
  echo "Prontus needs Apple's command line tools. Click Install in the window that opened, then run this again."; exit 1
fi
# This project was called Jhatpat for its first hour. Keep its settings and downloads, and remove the old command.
if [ -d "$HOME/.jhatpat" ] && [ ! -e "$HOME/.prontus" ]; then mv "$HOME/.jhatpat" "$HOME/.prontus"; echo "Moved your settings and downloads over"; fi

say "1. The prontus command"
PATH="$PATH:$HOME/.local/bin"  # where uv goes; a Terminal that was open before may not look there
if ! command -v uv >/dev/null; then
  if command -v brew >/dev/null; then brew install uv
  else
    echo "Installing uv, which Prontus needs, from https://astral.sh/uv"
    curl -LsSf https://astral.sh/uv/install.sh | sh
  fi
fi
uv tool uninstall jhatpat >/dev/null 2>&1 || true
uv tool install --force --python 3.13 --editable ".[voice,mcp,phone]"
export PATH="$(uv tool dir --bin):$PATH"
uv tool update-shell >/dev/null 2>&1 || true

say "2. The planner, for requests that need thinking"
if [ -e "$HOME/.prontus/config.toml" ]; then
  echo "Keeping your settings in ~/.prontus/config.toml"
elif [ -n "$quick" ]; then
  if ollama list >/dev/null 2>&1; then prontus init --language both
  else
    prontus init --planner none --language both
    echo "Everyday commands need no model. For harder requests later, install Ollama from https://ollama.com/download, open it, then run: prontus use local"
  fi
else
  echo "  1  A model on this Mac: private, free, works offline"
  echo "  2  Your Claude plan, through Claude Code: smarter, but the text of your screen goes to Anthropic"
  echo "  3  None for now: plain commands only"
  echo "  4  Your own Gemini key: nothing to download, the text of your screen goes to Google"
  echo "  5  Your own OpenAI key: nothing to download, paid, the text of your screen goes to OpenAI"
  choice=1; [ -n "$yes" ] || read -r -p "Choose [1] " choice
  called=Prontus; [ -n "$yes" ] || read -r -p "What do you want to call it? [Prontus] " called
  called="${called:-Prontus}"
  case "${choice:-1}" in
    2) prontus init --name "$called" --planner claude-code ;;
    3) prontus init --name "$called" --planner none ;;
    4|5) prontus init --name "$called" --planner none
       service=gemini; [ "$choice" = 5 ] && service=openai
       prontus use "$service" || echo "Not set up. Try again later with: prontus use $service" ;;
    *) prontus init --name "$called" ;;
  esac
fi
planner="$(sed -n 's/^planner = "\(.*\)"/\1/p' "$HOME/.prontus/config.toml")"
model="$(sed -n 's/^model = "\(.*\)"/\1/p' "$HOME/.prontus/config.toml")"
if [ "$planner" = ollama ] && [ -n "$model" ]; then
  if ! command -v ollama >/dev/null; then
    echo "Ollama is not installed. Get it from https://ollama.com/download, open it once, then run this again."
  elif ! ollama list >/dev/null 2>&1; then
    echo "Ollama is not running. Open the Ollama app, then run this again."
  elif ollama show "$model" >/dev/null 2>&1; then
    echo "$model is already here"
  elif ask "Download $model (3 to 9 GB)?"; then
    ollama pull "$model" || { echo "That download failed. Update Ollama, or set another model in ~/.prontus/config.toml."; }
  fi
fi

if [ -z "$quick" ] && [ -x "$(command -v claude || echo "$HOME/.local/bin/claude")" ]; then
  echo "Claude Code is here. It can take over when a request is too hard for the model on this Mac."
  echo "Only then, the text of the front window goes to Anthropic, under your own Claude plan. Undo it any time with: prontus helper none"
  if ask "Let Claude help with hard requests?"; then prontus helper claude --yes || true; fi
fi

say "3. Offline voice"
spoken=both
[ -n "$yes$quick" ] || read -r -p "What will you speak: english, hindi or both? [both] " spoken
prontus language >/dev/null
if ask "Download the speech model (about 650 MB unpacked)? You can type without it."; then
  prontus language "${spoken:-both}" || echo "Voice was not set up. Try again later with: prontus voice-setup"
fi

if command -v claude >/dev/null; then (cd "$HOME" && claude mcp remove --scope user jhatpat >/dev/null 2>&1) || true; fi

if [ -z "$quick" ]; then
say "4. Claude Code: agents and MCP servers"
if command -v claude >/dev/null; then
  if ask "Add four agents and up to three MCP servers for all your projects?"; then
    ./setup/setup-claude.sh || echo "Claude Code setup did not finish. Try again with: ./setup/setup-claude.sh"
  fi
else
  echo "Claude Code is not installed, so this is skipped."
fi

fi

if [ -n "$quick" ]; then say "4. The Mac app"; else
say "5. The Mac app and your other AI apps"
if ask "Let it run terminal commands? It shows you each one and waits for your yes."; then prontus terminal on; fi
if ask "Let the AI apps on this Mac (Claude, Codex, Gemini, Copilot, Cursor) use Prontus?"; then prontus connect --yes || true; fi
if ask "Let Apple Shortcuts, Siri and your own scripts send requests? Risky steps still ask you."; then prontus scripts on; fi
fi
had_app=""; [ -d "$HOME/Applications/Prontus.app" ] && had_app=1
if built="$(prontus app --no-open)"; then
  echo "$built"
  pkill -f "bin/prontus up" && sleep 1  # an older copy would keep running the old code
  open "$HOME/Applications/Prontus.app"
  if [ -n "$had_app" ] && [[ "$built" == Built* ]]; then
    echo "macOS forgets its permissions when the app is built anew. The next time you say \"share my screen\" it asks for that one again."
  fi
  echo "Opened Prontus. Allow it when macOS asks, under Accessibility (called Device Control and Data Access on macOS 27)."
  [ -n "$yes" ] || read -r -p "Press Return once you have allowed it. " || true
  sleep 8
fi

if [ -n "$quick" ]; then
  [ -d "$HOME/Applications/Prontus.app" ] || { echo "The app was not built. See the message above, then run this again."; exit 1; }
  say "Ready"
  echo "Press Control-Option-Space and type: open Notes and type hello"
  echo "Control-Option-M turns on the microphone. Esc twice stops it."
  echo "Prontus is in your Applications folder and in the menu bar at the top of the screen."
  echo
  echo "Extras, when you want them (all off until you turn them on):"
  echo "  Voice, if you skipped the speech model:     prontus language both"
  echo "  A model on this Mac, for harder requests:   prontus use local"
  echo "  Or your own key, nothing to download:       prontus use gemini  (or openai)"
  echo "  Terminal commands, your AI apps, Shortcuts: cd \"$PWD\" && ./install.sh"
  echo "  If something does not work:                 prontus doctor"
  echo "Open a new Terminal window to use the prontus command."
  exit 0
fi

say "6. Speed and permissions"
prontus doctor --save doctor.json || true

prontus picture || true  # how its windows look on this Mac, kept in ~/.prontus/pictures

say "7. How much does it understand?"
echo "About 170 everyday requests on made-up screens. Nothing on this Mac is opened, clicked or sent. This can take a few minutes."
if [ -n "$yes" ] && [ -n "$(find test-results.json -mmin -720 2>/dev/null)" ]; then echo "Tested in the last twelve hours. Again: prontus test"
elif ask "Run the test?"; then prontus test --save test-results.json || true; fi

say "Ready"
echo "Prontus is in your Applications folder and in the menu bar at the top of the screen."
echo "Control-Option-Space  show or hide the bar      Control-Option-M  microphone"
echo "Esc twice             stop                      Add your own: prontus keys \"ctrl+alt+n\" \"open Notes\""
echo "Check it again any time: prontus doctor --save doctor.json"
