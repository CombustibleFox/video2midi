#!/usr/bin/env python3
"""Run video2midi from a checkout: `python v2m.py video.mp4`."""

import sys

from video2midi.cli import main

if __name__ == '__main__':
	sys.exit(main())
