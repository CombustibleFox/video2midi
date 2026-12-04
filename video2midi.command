#!/bin/sh
# Open video2midi in your web browser. On macOS, double-click this file; on Linux, run
# ./video2midi.command (or mark it executable/"Allow launching" in your file manager).
# Videos given as arguments are opened straight away. Close this window to stop video2midi.
# The first run installs what video2midi needs (numpy, opencv, yt-dlp) if it is missing.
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

if ! "$PY" -c 'import numpy, cv2, yt_dlp' 2>/dev/null; then
	echo "video2midi needs a few Python packages (numpy, opencv, yt-dlp). Installing them now - this only happens once..."
	"$PY" -m pip install -r requirements.txt || "$PY" -m pip install --user -r requirements.txt || {
		echo "Installing the packages failed."
		echo "If your system manages Python packages itself, install them with it instead,"
		echo "e.g. sudo apt install python3-numpy python3-opencv yt-dlp, or use a virtual environment."
		exit 1
	}
fi

# YouTube changes often and old yt-dlp versions stop working: update it once it is a month old.
if ! "$PY" -c 'import sys; from video2midi.media import ytdlp_stale; sys.exit(ytdlp_stale())' 2>/dev/null; then
	echo "Updating yt-dlp, which downloads videos from YouTube..."
	"$PY" -m pip install -q -U yt-dlp || "$PY" -m pip install -q --user -U yt-dlp || echo "(could not update yt-dlp; carrying on)"
fi

exec "$PY" -m video2midi --gui "$@"
