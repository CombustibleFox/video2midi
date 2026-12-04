#!/bin/sh
# Open video2midi. On macOS, double-click this file; on Linux, run ./video2midi.command
# (or mark it executable/"Allow launching" in your file manager). Videos given as
# arguments are opened in the window.
# The first run installs what video2midi needs (numpy, opencv) if it is missing.
cd "$(dirname "$0")" || exit 1

PY=""
for candidate in python3 python; do
	if command -v "$candidate" >/dev/null 2>&1 &&
		"$candidate" -c 'import sys; sys.exit(sys.version_info < (3, 9))' 2>/dev/null; then
		PY="$candidate"
		break
	fi
done
if [ -z "$PY" ]; then
	echo "video2midi needs Python 3.9 or newer: https://www.python.org/downloads/"
	exit 1
fi

if ! "$PY" -c 'import tkinter' 2>/dev/null; then
	echo "This Python has no tkinter, which video2midi's window needs."
	echo "On Debian/Ubuntu: sudo apt install python3-tk   On macOS: install Python from python.org"
	exit 1
fi

if ! "$PY" -c 'import numpy, cv2' 2>/dev/null; then
	echo "video2midi needs a couple of Python packages (numpy, opencv). Installing them now - this only happens once..."
	"$PY" -m pip install -r requirements.txt || "$PY" -m pip install --user -r requirements.txt || {
		echo "Installing the packages failed."
		echo "If your system manages Python packages itself, install them with it instead,"
		echo "e.g. sudo apt install python3-numpy python3-opencv, or use a virtual environment."
		exit 1
	}
fi

exec "$PY" video2midi.pyw "$@"
