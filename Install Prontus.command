#!/bin/bash
# Double-click to install. Double-click again after allowing Accessibility, to check that everything works.
cd "$(dirname "$0")" || exit 1
./install.sh --quick
echo
echo "You can close this window."
