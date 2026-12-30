#!/bin/bash
# Install Prontus on a Mac with one line, and update it by running the same line again:
#   curl -fsSL https://tanmayarya29.github.io/prontus/get.sh | bash
# It puts the code in ~/.local/share/prontus and runs the short install there. For every option:
#   curl -fsSL https://tanmayarya29.github.io/prontus/get.sh | bash -s -- --full
set -euo pipefail

main() { # everything is in here, so a download that stops half way runs nothing
  local ref="${PRONTUS_REF:-main}" dir="$HOME/.local/share/prontus" mode=--quick
  [ "${1:-}" = --full ] && mode=""
  [ "$(uname)" = Darwin ] || { echo "Prontus runs on macOS for now."; exit 1; }
  if [ -e "$dir" ] && { [ -d "$dir/.git" ] || ! grep -qx 'name = "prontus"' "$dir/pyproject.toml" 2>/dev/null; }; then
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

  cd "$dir"
  # Piped into bash, this script is on standard input, so questions are answered from the keyboard instead.
  if (exec </dev/tty) 2>/dev/null; then bash install.sh $mode </dev/tty; else bash install.sh $mode </dev/null; fi
}

main "$@"
