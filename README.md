# video2midi

Turn falling-notes piano videos (Synthesia and its many look-alikes) into MIDI files.
No setup and no clicking on keys: give it a video and it finds the keyboard, works out
which key is which, watches every key light up, and writes one MIDI track per hand colour.

Use it from a window or from the command line.

## Quick start

1. Install [Python](https://www.python.org/downloads/) 3.9 or newer. On Windows, tick
   *Add python.exe to PATH* in the installer.
2. Download this project (*Code → Download ZIP*) and unzip it.
3. Double-click **`video2midi.bat`** on Windows or **`video2midi.command`** on macOS. On
   Linux, run `./video2midi.command`.

The first time, the launcher installs the two packages video2midi needs (NumPy and
OpenCV), which takes a minute. After that it opens the window straight away. On Windows
you can also drop video files onto `video2midi.bat` to open them in the window.

To get a video, any downloader works, for example
[yt-dlp](https://github.com/yt-dlp/yt-dlp): `yt-dlp -f "bv*[height<=720]" URL`.
720p is plenty.

## Install by hand

```
pip install -r requirements.txt
```

or `pip install .` for the `video2midi` and `video2midi-gui` commands. The window uses
tkinter, which comes with Python. On some Linux distributions it is a separate package,
such as `python3-tk`.

## The window

Use the launcher, double-click `video2midi.pyw`, or run `python -m video2midi` with no
arguments.

1. **Add videos…** Each one is checked straight away. The *Keyboard* tab shows what was
   found: every key's sample area is outlined and the Cs are labelled.
2. If the keyboard was missed or found in the wrong place, **drag across the keyboard** in
   the picture to show where it is. Tick *Whole frame* to see the entire video frame.
3. Pick the options you need, then press **Convert**. Every video in the list is converted.
   The *Notes* tab shows a piano roll of the result, and *Open folder* takes you to the
   MIDI files.

The options are the same as on the command line, described below.

## Command line

```
python -m video2midi VIDEO [VIDEO or FOLDER ...] [options]
```

| Option | What it does |
| --- | --- |
| `-o, --output PATH` | Output `.mid` file, or a folder when converting several videos. Default: next to the video. |
| `--start T`, `--end T` | Only convert part of the video (`95`, `1:35`, `0:01:35`). |
| `--split-at NOTE` | For one-colour videos: notes below `NOTE` (e.g. `C4`) go to a left-hand track. |
| `--single-track` | Ignore colours and put everything on one track. |
| `--sensitivity X` | Above 1 catches fainter key lighting, below 1 is stricter. Default 1. |
| `--min-duration S` | Drop notes shorter than `S` seconds. Default 0.03. |
| `--hue-tolerance DEG` | How different two colours must be to count as separate hands. Default 30. |
| `--octave-shift N` | Move every note `N` octaves (see *Pitch* below). |
| `--keyboard-rows TOP BOTTOM` | Only look for the keyboard between these pixel rows. |
| `--bpm BPM` | Tempo written to the file. Note timing is the same either way. Default 120. |
| `--debug DIR` | Write `keyboard.png` (what was detected), `notes.png` (piano roll) and `info.txt`. |
| `--gui` | Open the window with these videos already added. |

`python v2m.py ...` still works as a shortcut for `python -m video2midi ...`.

## How it works

1. **Find the keyboard.** About 50 frames from across the video are merged into a
   per-pixel median, which erases falling notes, glow and particles. The row band with
   many narrow, evenly sized dark runs is the black keys; the bright band under it is
   the white keys. If there is a long intro or the keyboard is sometimes hidden, it
   falls back to single frames and uses the layout most of them agree on.
2. **Map the keys.** A regular grid of white keys is fitted to the separator lines
   between them (or to the black keys when there are no lines). The gaps with no black
   key are E–F and B–C, which names every key.
3. **Read every frame.** Each key gets a small sample area. White keys are sampled
   below the black keys and black keys in their middle, away from the glow above the
   keyboard, so a lit key never looks like its neighbour. Decoding runs at several
   hundred frames per second.
4. **Detect presses.** Each key is compared with its own idle colour (CIE Lab).
   Watermarks, labels printed on keys and uneven lighting cancel out. The on/off
   threshold is learned from the video: the empty gap between idle noise and lit keys,
   set separately for white and black keys. Frames where most of the keyboard changes
   at once (cuts, fades, title cards) are ignored, and global brightness pulses are
   cancelled.
5. **Separate the hands.** The hue of the lit keys is clustered. White and black keys
   are clustered separately, because renderers usually light black keys in a darker
   shade, and then matched up. Tracks are ordered from lowest to highest, so two
   colours become *Left hand* and *Right hand*. A key that passes from one hand to the
   other without a gap is split into two notes.

## Pitch

The C nearest the middle of the keyboard is taken to be C4 (middle C). That is exact
for 88, 76, 61 and 49-key keyboards. For zoomed-in videos that show only part of the
keyboard it is usually right, because they tend to centre on middle C. If the result
is an octave off, use `--octave-shift 1` or `--octave-shift -1`.

## When a video doesn't convert well

Look at the *Keyboard* tab in the window, or run with `--debug out` and open
`out/keyboard.png`. Every key's sample area is outlined and the Cs are labelled.

- **Keyboard not found or found in the wrong place:** drag across it in the window, or
  use `--keyboard-rows TOP BOTTOM`.
- **Missed notes:** raise `--sensitivity` (e.g. 1.5).
- **Ghost notes:** lower `--sensitivity` (e.g. 0.7) or raise `--min-duration`.
- **Hands merged into one track:** lower `--hue-tolerance`, or use `--split-at C4`
  if both hands share a colour.
- **Hands split into too many tracks:** raise `--hue-tolerance`, or use `--single-track`.

Known limits: the keyboard must be a flat, straight-on rendering (not camera footage
of a real piano), it must stay in one place for the whole video, and a note re-struck
with no visible gap between the two presses is read as one long note.

## Development

```
pip install -r requirements.txt pytest ruff
python -m pytest
ruff check . && ruff format --check .
```

The tests render synthetic videos with known notes, including full and cropped
keyboards, two hands, glow bleed, particles, watermarks, intros and low-contrast
colours, and check that every note comes back at the right time.

Based on [svsdval/video2midi](https://github.com/svsdval/video2midi). GPL-3.0.
