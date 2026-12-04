"""Double-click to open video2midi in your web browser (no console window on Windows).

It stops by itself a few minutes after its browser tab is closed.
video2midi.bat / video2midi.command do the same and also install what is missing.
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

try:
	from video2midi.server import gui_main
except ImportError as e:
	message = (
		f'video2midi could not start: {e}.\n\n'
		'Run video2midi.bat (Windows) or video2midi.command (macOS/Linux) once to install what it needs, '
		'or run:\n\n    python -m pip install -r requirements.txt'
	)
	try:
		import tkinter
		from tkinter import messagebox

		root = tkinter.Tk()
		root.withdraw()
		messagebox.showerror('video2midi', message)
	except ImportError:
		print(message, file=sys.stderr)
	sys.exit(1)

sys.exit(gui_main())
