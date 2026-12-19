"""Desktop window for video2midi (tkinter: nothing extra to install).

Add videos, check the keyboard it found, press Convert. If the keyboard was
missed or found in the wrong place, drag across it in the picture.
"""

from __future__ import annotations

import base64
import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import TYPE_CHECKING, Any

import cv2
import numpy as np

from .cli import VIDEO_EXTS, parse_time
from .convert import Cancelled, Options, Result, convert, locate_keyboard
from .debug import draw_keyboard, draw_piano_roll
from .keyboard import KeyboardNotFoundError, parse_note
from .memory import release
from .notes import Settings
from .video import Video

if TYPE_CHECKING:
	from .keyboard import Keyboard

PAD = 6


def to_photo(image: np.ndarray, max_w: int, max_h: int, upscale: bool = False) -> tuple[tk.PhotoImage, float]:
	"""A Tk image of a BGR array scaled to fit, and the scale used."""
	h, w = image.shape[:2]
	scale = min(max_w / w, max_h / h)
	if not upscale:
		scale = min(scale, 1.0)
	size = (max(1, int(w * scale)), max(1, int(h * scale)))
	resized = cv2.resize(image, size, interpolation=cv2.INTER_AREA if scale < 1 else cv2.INTER_NEAREST)
	ok, png = cv2.imencode('.png', resized)
	if not ok:
		msg = 'could not encode image'
		raise ValueError(msg)
	return tk.PhotoImage(data=base64.b64encode(png.tobytes())), scale


def open_in_file_manager(path: str) -> None:
	if sys.platform.startswith('win'):
		os.startfile(path)
	elif sys.platform == 'darwin':
		subprocess.Popen(['open', path])
	else:
		subprocess.Popen(['xdg-open', path])


class Item:
	"""One video in the list."""

	def __init__(self, iid: str, path: str) -> None:
		self.iid = iid  # row id in the list (paths make poor Tcl ids)
		self.path = path
		self.name = os.path.basename(path)
		self.image: np.ndarray | None = None  # clean frame the keyboard was searched in
		self.keyboard: Keyboard | None = None
		self.rows: tuple[int, int] | None = None  # user-marked search band
		self.error = ''
		self.searching = False
		self.result: Result | None = None
		self.output = ''
		self.status = 'Waiting'


class App:
	def __init__(self, root: tk.Tk, paths: list[str] | None = None) -> None:
		self.root = root
		self.items: dict[str, Item] = {}  # by list row id
		self._next_id = 0
		self.events: queue.Queue[tuple[Any, ...]] = queue.Queue()
		self.cancel = threading.Event()
		self.worker: threading.Thread | None = None
		self.last_output_dir = ''
		self._photos: dict[str, tk.PhotoImage] = {}
		self._preview_scale = 1.0
		self._drag_start: int | None = None

		root.title('video2midi')
		root.minsize(980, 720)
		root.geometry('1180x820')
		style = ttk.Style(root)
		for theme in ('vista', 'aqua', 'clam'):
			if theme in style.theme_names():
				style.theme_use(theme)
				break
		style.configure('Big.TButton', padding=(18, 6))

		self.hands = tk.StringVar(value='colour')
		self.split_note = tk.StringVar(value='C4')
		self.sensitivity = tk.DoubleVar(value=1.0)
		self.min_duration = tk.StringVar(value='0.03')
		self.octave = tk.StringVar(value='0')
		self.start = tk.StringVar()
		self.end = tk.StringVar()
		self.save_mode = tk.StringVar(value='next')
		self.out_dir = tk.StringVar()
		self.whole_frame = tk.BooleanVar(value=False)

		self._build()
		self.root.after(50, self._poll)
		self.add_files(paths or [])

	# ----------------------------------------------------------------- layout

	def _build(self) -> None:
		root = self.root
		root.columnconfigure(0, weight=1)
		root.rowconfigure(0, weight=1)
		main = ttk.Frame(root, padding=PAD * 2)
		main.grid(sticky='nsew')
		main.columnconfigure(0, weight=1)
		main.columnconfigure(1, weight=1)
		main.rowconfigure(1, weight=1)

		# Videos list (top left)
		left = ttk.LabelFrame(main, text='Videos', padding=PAD)
		left.grid(row=0, column=0, sticky='nsew', padx=(0, PAD))
		left.rowconfigure(0, weight=1)
		left.columnconfigure((0, 1, 2), weight=1)
		self.tree = ttk.Treeview(left, columns=('status',), show='tree headings', height=6, selectmode='browse')
		self.tree.heading('#0', text='File')
		self.tree.heading('status', text='Status')
		self.tree.column('#0', width=260)
		self.tree.column('status', width=140, stretch=False)
		self.tree.grid(row=0, column=0, columnspan=3, sticky='nsew')
		self.tree.bind('<<TreeviewSelect>>', lambda _: self._show_selected())
		self.tree.bind('<Delete>', lambda _: self.remove_selected())
		ttk.Button(left, text='Add videos…', command=self.ask_files).grid(row=1, column=0, sticky='ew', pady=(PAD, 0))
		ttk.Button(left, text='Remove', command=self.remove_selected).grid(row=1, column=1, sticky='ew', pady=(PAD, 0))
		ttk.Button(left, text='Clear', command=self.clear).grid(row=1, column=2, sticky='ew', pady=(PAD, 0))

		# Options (top right)
		opts = ttk.LabelFrame(main, text='Options', padding=PAD)
		opts.grid(row=0, column=1, sticky='nsew')
		opts.columnconfigure(1, weight=1)
		row = 0

		def label(text: str) -> None:
			ttk.Label(opts, text=text).grid(row=row, column=0, sticky='w', padx=(0, PAD), pady=2)

		label('Hands')
		hands = ttk.Frame(opts)
		hands.grid(row=row, column=1, sticky='w')
		for text, value in (('By colour', 'colour'), ('One track', 'one'), ('Split at', 'split')):
			ttk.Radiobutton(hands, text=text, value=value, variable=self.hands, command=self._sync).pack(
				side='left', padx=(0, PAD * 2 if value != 'split' else 4)
			)
		self.split_entry = ttk.Entry(hands, textvariable=self.split_note, width=5)
		self.split_entry.pack(side='left')

		row += 1
		label('Sensitivity')
		sens = ttk.Frame(opts)
		sens.grid(row=row, column=1, sticky='ew')
		sens.columnconfigure(0, weight=1)
		ttk.Scale(sens, from_=0.5, to=2.0, variable=self.sensitivity, command=lambda _: self._sync()).grid(
			row=0, column=0, sticky='ew'
		)
		self.sens_label = ttk.Label(sens, width=16)
		self.sens_label.grid(row=0, column=1, padx=(PAD, 0))

		row += 1
		label('Shortest note')
		misc = ttk.Frame(opts)
		misc.grid(row=row, column=1, sticky='w')
		ttk.Spinbox(misc, from_=0, to=1, increment=0.01, textvariable=self.min_duration, width=6).pack(side='left')
		ttk.Label(misc, text='seconds').pack(side='left', padx=(4, PAD * 3))
		ttk.Label(misc, text='Octave shift').pack(side='left', padx=(0, 4))
		ttk.Spinbox(misc, from_=-4, to=4, increment=1, textvariable=self.octave, width=4, command=self._draw_preview).pack(
			side='left'
		)

		row += 1
		label('Part of video')
		part = ttk.Frame(opts)
		part.grid(row=row, column=1, sticky='w')
		ttk.Label(part, text='from').pack(side='left')
		ttk.Entry(part, textvariable=self.start, width=7).pack(side='left', padx=4)
		ttk.Label(part, text='to').pack(side='left')
		ttk.Entry(part, textvariable=self.end, width=7).pack(side='left', padx=4)
		ttk.Label(part, text='m:ss, empty = all', foreground='#666').pack(side='left', padx=4)

		row += 1
		label('Save MIDI')
		save = ttk.Frame(opts)
		save.grid(row=row, column=1, sticky='ew')
		save.columnconfigure(2, weight=1)
		ttk.Radiobutton(save, text='Next to video', value='next', variable=self.save_mode, command=self._sync).grid(
			row=0, column=0, padx=(0, PAD * 2)
		)
		ttk.Radiobutton(save, text='In', value='folder', variable=self.save_mode, command=self._sync).grid(
			row=0, column=1, padx=(0, 4)
		)
		self.dir_entry = ttk.Entry(save, textvariable=self.out_dir)
		self.dir_entry.grid(row=0, column=2, sticky='ew')
		self.dir_button = ttk.Button(save, text='Browse…', command=self.ask_dir)
		self.dir_button.grid(row=0, column=3, padx=(4, 0))

		# Preview tabs (full width)
		self.tabs = ttk.Notebook(main)
		self.tabs.grid(row=1, column=0, columnspan=2, sticky='nsew', pady=PAD)
		kb_tab = ttk.Frame(self.tabs, padding=PAD)
		kb_tab.columnconfigure(0, weight=1)
		kb_tab.rowconfigure(0, weight=1)
		self.preview = tk.Canvas(kb_tab, background='#202020', highlightthickness=0, cursor='crosshair', height=260)
		self.preview.grid(row=0, column=0, columnspan=2, sticky='nsew')
		self.preview.bind('<Configure>', lambda _: self._draw_preview())
		self.preview.bind('<ButtonPress-1>', self._drag_begin)
		self.preview.bind('<B1-Motion>', self._drag_move)
		self.preview.bind('<ButtonRelease-1>', self._drag_end)
		self.kb_info = ttk.Label(kb_tab, text='Add a video to see the keyboard it finds.')
		self.kb_info.grid(row=1, column=0, sticky='w', pady=(PAD, 0))
		ttk.Checkbutton(kb_tab, text='Whole frame', variable=self.whole_frame, command=self._draw_preview).grid(
			row=1, column=1, sticky='e', pady=(PAD, 0)
		)
		ttk.Label(
			kb_tab,
			text='Wrong place, or nothing found? Drag across the keyboard in the picture to show where it is.',
			foreground='#666',
		).grid(row=2, column=0, columnspan=2, sticky='w')
		self.tabs.add(kb_tab, text='Keyboard')

		notes_tab = ttk.Frame(self.tabs, padding=PAD)
		notes_tab.columnconfigure(0, weight=1)
		notes_tab.rowconfigure(0, weight=1)
		self.roll = tk.Canvas(notes_tab, background='#181818', highlightthickness=0)
		self.roll.grid(row=0, column=0, sticky='nsew')
		xs = ttk.Scrollbar(notes_tab, orient='horizontal', command=self.roll.xview)
		xs.grid(row=1, column=0, sticky='ew')
		self.roll.configure(xscrollcommand=xs.set)
		self.roll.bind('<Configure>', lambda _: self._draw_roll())
		self.roll.bind('<MouseWheel>', lambda e: self.roll.xview_scroll(-1 if e.delta > 0 else 1, 'pages'))
		self.roll_info = ttk.Label(notes_tab, text='Convert a video to see its notes here.')
		self.roll_info.grid(row=2, column=0, sticky='w', pady=(PAD, 0))
		self.tabs.add(notes_tab, text='Notes')

		# Actions
		bar = ttk.Frame(main)
		bar.grid(row=2, column=0, columnspan=2, sticky='ew')
		bar.columnconfigure(2, weight=1)
		self.convert_button = ttk.Button(bar, text='Convert', style='Big.TButton', command=self.start_convert)
		self.convert_button.grid(row=0, column=0)
		self.cancel_button = ttk.Button(bar, text='Cancel', command=self.cancel.set, state='disabled')
		self.cancel_button.grid(row=0, column=1, padx=PAD)
		self.progress = ttk.Progressbar(bar, maximum=1.0)
		self.progress.grid(row=0, column=2, sticky='ew', padx=PAD)
		self.open_button = ttk.Button(bar, text='Open folder', command=self.open_output, state='disabled')
		self.open_button.grid(row=0, column=3)

		# Log
		logf = ttk.Frame(main)
		logf.grid(row=3, column=0, columnspan=2, sticky='nsew', pady=(PAD, 0))
		logf.columnconfigure(0, weight=1)
		self.log_text = tk.Text(logf, height=5, wrap='word', state='disabled', relief='flat', background='#f4f4f4')
		self.log_text.grid(row=0, column=0, sticky='nsew')
		ys = ttk.Scrollbar(logf, command=self.log_text.yview)
		ys.grid(row=0, column=1, sticky='ns')
		self.log_text.configure(yscrollcommand=ys.set)

		self._sync()

	def _sync(self) -> None:
		self.split_entry.configure(state='normal' if self.hands.get() == 'split' else 'disabled')
		folder = 'normal' if self.save_mode.get() == 'folder' else 'disabled'
		self.dir_entry.configure(state=folder)
		self.dir_button.configure(state=folder)
		s = self.sensitivity.get()
		hint = 'stricter' if s < 0.95 else 'more notes' if s > 1.05 else 'default'
		self.sens_label.configure(text=f'{s:.2f} ({hint})')

	# ------------------------------------------------------------------ files

	def ask_files(self) -> None:
		patterns = ' '.join(f'*{e}' for e in VIDEO_EXTS)
		paths = filedialog.askopenfilenames(
			parent=self.root, title='Add videos', filetypes=[('Videos', patterns), ('All files', '*.*')]
		)
		self.add_files(list(paths))

	def ask_dir(self) -> None:
		path = filedialog.askdirectory(parent=self.root, title='Save MIDI files in')
		if path:
			self.out_dir.set(path)

	def add_files(self, paths: list[str]) -> None:
		for given in paths:
			path = os.path.abspath(given)
			if os.path.isdir(path):
				self.add_files([os.path.join(path, f) for f in sorted(os.listdir(path)) if f.lower().endswith(VIDEO_EXTS)])
				continue
			if any(i.path == path for i in self.items.values()) or not os.path.isfile(path):
				continue
			self._next_id += 1
			item = Item(f'v{self._next_id}', path)
			self.items[item.iid] = item
			self.tree.insert('', 'end', iid=item.iid, text=item.name, values=(item.status,))
			self._search_keyboard(item)
		if paths and not self.tree.selection() and self.items:
			self.tree.selection_set(next(iter(self.items)))

	def remove_selected(self) -> None:
		if self._busy():
			return
		for iid in self.tree.selection():
			self.tree.delete(iid)
			self.items.pop(iid, None)
		self._show_selected()

	def clear(self) -> None:
		if self._busy():
			return
		self.tree.delete(*self.tree.get_children())
		self.items.clear()
		self._show_selected()

	def _selected(self) -> Item | None:
		sel = self.tree.selection()
		return self.items.get(sel[0]) if sel else None

	def _set_status(self, item: Item, status: str) -> None:
		item.status = status
		if self.tree.exists(item.iid):
			self.tree.set(item.iid, 'status', status)

	# --------------------------------------------------------------- keyboard

	def _search_keyboard(self, item: Item) -> None:
		item.searching = True
		item.error = ''
		self._set_status(item, 'Finding keyboard…')

		def work() -> None:
			image, kb, error = None, None, ''
			try:
				with Video(item.path) as video:
					try:
						kb, image = locate_keyboard(video, Options(keyboard_rows=item.rows))
					except KeyboardNotFoundError as e:
						error = str(e)
						frames = video.sample(9)
						if frames:
							image = np.median(np.stack(frames), axis=0).astype(np.uint8)
			except OSError as e:
				error = str(e)
			release()
			self.events.put(('keyboard', item.iid, kb, image, error))

		threading.Thread(target=work, daemon=True).start()

	def _octave(self) -> int:
		try:
			return int(self.octave.get())
		except ValueError:
			return 0

	def _draw_preview(self) -> None:
		c = self.preview
		c.delete('all')
		item = self._selected()
		w, h = max(c.winfo_width(), 50), max(c.winfo_height(), 50)
		if item is None:
			self.kb_info.configure(text='Add a video to see the keyboard it finds.')
			return
		if item.image is None:
			c.create_text(w // 2, h // 2, text=item.error or 'Looking for the keyboard…', fill='#ddd')
			self.kb_info.configure(text=item.error or 'Looking for the keyboard…')
			return
		img = item.image
		crop = 0
		if item.keyboard is not None:
			kb = item.keyboard.shifted(self._octave())
			pad = np.zeros((22, img.shape[1], 3), np.uint8)
			img = draw_keyboard(np.vstack([img, pad]), kb)
			if not self.whole_frame.get():
				crop = max(0, kb.top - (kb.bottom - kb.top))
				img = img[crop : kb.bottom + 22]
			whites = sum(not k.black for k in kb.keys)
			text = f'Found {len(kb.keys)} keys ({whites} white), {kb.keys[0].name} to {kb.keys[-1].name}.'
			if kb.confidence < 0.9:
				text += f'  Not sure about the note names ({kb.confidence:.0%} match).'
			self.kb_info.configure(text=text)
		else:
			self.kb_info.configure(text=f'{item.error[:1].upper()}{item.error[1:]}.')
		photo, self._preview_scale = to_photo(img, w, h, upscale=True)
		self._photos['preview'] = photo
		c.create_image(w // 2, h // 2, image=photo, anchor='center')
		self._preview_origin = (w // 2 - photo.width() // 2, h // 2 - photo.height() // 2)
		self._preview_crop = crop
		if item.rows:
			ox, oy = self._preview_origin
			y0, y1 = (oy + (r - crop) * self._preview_scale for r in item.rows)
			c.create_rectangle(ox, y0, ox + photo.width(), y1, outline='#3af', dash=(4, 3))

	def _drag_begin(self, event: tk.Event) -> None:
		item = self._selected()
		if item is None or item.image is None or item.searching:
			return
		self._drag_start = event.y
		self.preview.delete('drag')

	def _drag_move(self, event: tk.Event) -> None:
		if self._drag_start is None:
			return
		self.preview.delete('drag')
		self.preview.create_rectangle(
			0, self._drag_start, self.preview.winfo_width(), event.y, outline='#3af', width=2, tags='drag'
		)

	def _drag_end(self, event: tk.Event) -> None:
		item = self._selected()
		if self._drag_start is None or item is None or item.image is None:
			return
		_, oy = getattr(self, '_preview_origin', (0, 0))
		crop = getattr(self, '_preview_crop', 0)
		ys = sorted(int((y - oy) / self._preview_scale) + crop for y in (self._drag_start, event.y))
		self._drag_start = None
		top, bottom = max(ys[0], 0), min(ys[1], item.image.shape[0])
		if bottom - top < 8:
			self.preview.delete('drag')
			return
		item.rows = (top, bottom)
		item.keyboard = None
		self._log(f'{item.name}: looking for the keyboard between rows {top} and {bottom}')
		self._search_keyboard(item)
		self._draw_preview()

	# ------------------------------------------------------------------ notes

	def _draw_roll(self) -> None:
		c = self.roll
		c.delete('all')
		item = self._selected()
		if item is None or item.result is None or not item.result.notes:
			self.roll_info.configure(
				text='Convert a video to see its notes here.' if not (item and item.result) else 'No notes found.'
			)
			c.configure(scrollregion=(0, 0, 0, 0))
			return
		notes = item.result.notes
		low, high = min(n.pitch for n in notes) - 2, max(n.pitch for n in notes) + 2
		img = draw_piano_roll(notes, item.result.duration, low, high, px_per_sec=60)
		h = max(c.winfo_height(), 50)
		scale = min(h / img.shape[0], 3.0)
		big = cv2.resize(img, (int(img.shape[1] * scale), int(img.shape[0] * scale)), interpolation=cv2.INTER_NEAREST)
		photo, _ = to_photo(big, big.shape[1], big.shape[0])
		self._photos['roll'] = photo
		c.create_image(0, 0, image=photo, anchor='nw')
		c.configure(scrollregion=(0, 0, photo.width(), photo.height()))
		tracks = sorted({n.track for n in notes})
		per = [str(sum(n.track == t for n in notes)) for t in tracks]
		self.roll_info.configure(
			text=f'{len(notes)} notes on {len(tracks)} track{"s" if len(tracks) > 1 else ""} ({" + ".join(per)}), '
			f'saved as {os.path.basename(item.output)}. Scroll sideways for the rest.'
		)

	def _show_selected(self) -> None:
		self._draw_preview()
		self._draw_roll()

	# ---------------------------------------------------------------- convert

	def _busy(self) -> bool:
		return self.worker is not None and self.worker.is_alive()

	def _options(self) -> Options | None:
		try:
			split = parse_note(self.split_note.get()) if self.hands.get() == 'split' else None
			start = parse_time(self.start.get()) if self.start.get().strip() else 0.0
			end = parse_time(self.end.get()) if self.end.get().strip() else None
			min_duration = float(self.min_duration.get())
			octave = int(self.octave.get())
		except (ValueError, IndexError):
			messagebox.showerror(
				'video2midi', 'Please check the options: times look like 1:15, notes like C4.', parent=self.root
			)
			return None
		if self.save_mode.get() == 'folder' and not self.out_dir.get().strip():
			messagebox.showerror('video2midi', 'Choose a folder to save the MIDI files in.', parent=self.root)
			return None
		return Options(
			start=start,
			end=end,
			octave_shift=octave,
			settings=Settings(
				sensitivity=float(self.sensitivity.get()),
				min_duration=min_duration,
				split_at=split,
				single_track=self.hands.get() == 'one',
			),
		)

	def _output_for(self, item: Item) -> str:
		stem = os.path.splitext(item.name)[0] + '.mid'
		if self.save_mode.get() == 'folder':
			return os.path.join(self.out_dir.get().strip(), stem)
		return os.path.join(os.path.dirname(item.path), stem)

	def start_convert(self) -> None:
		if self._busy():
			return
		todo = list(self.items.values())
		if not todo:
			self.ask_files()
			return
		options = self._options()
		if options is None:
			return
		if self.save_mode.get() == 'folder':
			os.makedirs(self.out_dir.get().strip(), exist_ok=True)
		self.cancel.clear()
		self.convert_button.configure(state='disabled')
		self.cancel_button.configure(state='normal')
		self.progress.configure(value=0)
		jobs = [(item, self._output_for(item)) for item in todo]
		for item, _ in jobs:
			self._set_status(item, 'Queued')

		def work() -> None:
			for i, (item, output) in enumerate(jobs):
				if self.cancel.is_set():
					break
				self.events.put(('status', item.iid, 'Converting…'))

				def progress(frac: float, i: int = i) -> None:
					if self.cancel.is_set():
						raise Cancelled
					self.events.put(('progress', (i + frac) / len(jobs)))

				opts = Options(**{**options.__dict__, 'keyboard_rows': item.rows})
				known = (item.keyboard, item.image) if item.keyboard is not None and item.image is not None else None
				try:
					result = convert(
						item.path,
						output,
						opts,
						log=lambda msg: self.events.put(('log', msg)),
						progress=progress,
						keyboard=known,
					)
					self.events.put(('done', item.iid, result, output))
				except Cancelled:
					self.events.put(('status', item.iid, 'Cancelled'))
					break
				except (KeyboardNotFoundError, OSError) as e:
					self.events.put(('log', f'{item.name}: {e}'))
					self.events.put(('status', item.iid, 'Failed'))
				except Exception as e:
					self.events.put(('log', f'{item.name}: unexpected error: {e!r}'))
					self.events.put(('status', item.iid, 'Failed'))
				finally:
					release()
			self.events.put(('finished',))

		self.worker = threading.Thread(target=work, daemon=True)
		self.worker.start()

	def open_output(self) -> None:
		if self.last_output_dir:
			open_in_file_manager(self.last_output_dir)

	# ------------------------------------------------------------------ events

	def _log(self, msg: str) -> None:
		self.log_text.configure(state='normal')
		self.log_text.insert('end', msg + '\n')
		self.log_text.see('end')
		self.log_text.configure(state='disabled')

	def _poll(self) -> None:
		try:
			while True:
				self._handle(self.events.get_nowait())
		except queue.Empty:
			pass
		self.root.after(50, self._poll)

	def _handle(self, event: tuple[Any, ...]) -> None:
		kind = event[0]
		if kind == 'keyboard':
			_, iid, kb, image, error = event
			item = self.items.get(iid)
			if item is None:
				return
			item.searching = False
			item.keyboard, item.image, item.error = kb, image, error
			if kb is not None:
				self._set_status(item, f'Ready · {len(kb.keys)} keys')
			else:
				self._set_status(item, 'No keyboard found')
				self._log(f'{item.name}: {error}. Drag across the keyboard in the picture to show where it is.')
			if self._selected() is item:
				self._draw_preview()
		elif kind == 'status':
			item = self.items.get(event[1])
			if item:
				self._set_status(item, event[2])
		elif kind == 'progress':
			self.progress.configure(value=event[1])
		elif kind == 'log':
			self._log(event[1])
		elif kind == 'done':
			_, iid, result, output = event
			item = self.items.get(iid)
			if item:
				item.result, item.output = result, output
				self._set_status(item, f'Done · {len(result.notes)} notes')
				self.last_output_dir = os.path.dirname(os.path.abspath(output))
				self.open_button.configure(state='normal')
				if self._selected() is item:
					self._draw_roll()
					self.tabs.select(1)
		elif kind == 'finished':
			self.convert_button.configure(state='normal')
			self.cancel_button.configure(state='disabled')
			if self.cancel.is_set():
				self._log('Cancelled.')
			else:
				self.progress.configure(value=1.0)


def main(paths: list[str] | None = None) -> int:
	if sys.platform.startswith('win'):
		try:  # sharp text on high-DPI screens
			import ctypes  # noqa: PLC0415

			ctypes.windll.shcore.SetProcessDpiAwareness(1)
		except (AttributeError, OSError):
			pass
	root = tk.Tk()
	App(root, paths if paths is not None else sys.argv[1:])
	root.mainloop()
	return 0


if __name__ == '__main__':
	sys.exit(main())
