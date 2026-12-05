# video2midi

Turn falling-notes piano videos (Synthesia and its many look-alikes) into MIDI files.
No setup and no clicking on keys: give it a video and it finds the keyboard, works out
which key is which, watches every key light up, and writes one MIDI track per hand colour.

Use it in your web browser or from the command line. Everything runs on your own computer.

## Quick start

1. Install [Python](https://www.python.org/downloads/) 3.9 or newer. On Windows, tick
   *Add python.exe to PATH* in the installer.
2. Download this project (*Code → Download ZIP*) and unzip it.
3. Double-click **`video2midi.bat`** on Windows or **`video2midi.command`** on macOS. On
   Linux, run `./video2midi.command`.

The first time, the launcher installs the packages video2midi needs (NumPy, OpenCV and
yt-dlp), which takes a minute. After that it opens video2midi in your web browser straight
away. On Windows you can also drop video files onto `video2midi.bat` to open them.

Paste a YouTube link, or drop in a video file. YouTube changes often and older versions of
yt-dlp (the downloader) stop working, so when a download fails the page offers to update
yt-dlp and try again; the launchers also update it once it is a month old. If YouTube
still refuses, save the video with any downloader, for example [yt-dlp](https://github.com/yt-dlp/yt-dlp):
`yt-dlp -f "bv*[height<=720]" URL`. 720p is plenty.

## Install by hand

```
pip install -r requirements.txt
```

or `pip install .[youtube]` for the `video2midi` and `video2midi-gui` commands
(leave out `[youtube]` if you will not paste links). The browser page is part of the
package, so Node.js is only needed to change it (see *Development*).

## The browser window

Run the launcher, double-click `video2midi.pyw`, or run `python -m video2midi` with no
arguments. video2midi starts a small server on `127.0.0.1` (this computer only) and opens
it in your browser. Videos stay on your computer.

1. **Choose a video.** Drop a file on the page or paste a YouTube link, and choose how the
   notes are split into tracks: *By colour* (one track per hand colour), *Split at a key*
   (for videos where both hands share a colour) or *One track*.
2. **Check detection.** The page shows a frame with every key's sample area outlined
   (green on white keys, pink on black keys) and every C labelled. If the keyboard was
   missed or found in the wrong place, **drag across the keyboard** in the picture to show
   where it is. If the notes come out an octave off, use the *Octave* buttons. *Timing*
   chooses between *Exact timing* (notes keep the times they were played at) and snapping
   to 1/32, 1/16 or 1/8 notes for tidy sheet music.
   While the video converts, a **live preview** shows the frame being read (keys seen lit are
   outlined) next to a scrolling piano roll of the notes found so far, in the colours of the
   video, with how fast it is reading and roughly how long is left. It is a quick first
   pass; the finished notes are worked out once the whole video is read. Untick *Live
   preview* to hide it.
3. **Result.** A piano roll with playback (Space plays and pauses, ←/→ skip 2 seconds),
   beat and bar lines from the tempo written to the file, a button per track to hear it on
   its own, and downloads of the whole MIDI file or of a single track. Files are named
   after the video. Like the MIDI file, the roll starts at the first note: the intro before
   it is trimmed off (untick *Start the file at the first note* to keep it). *Adjust and
   convert again* goes back to step 2 with everything kept.

*More options* holds sensitivity, shortest note, colour difference between hands, part
of the video, a fixed tempo instead of the one found in the music, whether to follow tempo
changes, whether the file starts at the first note, and whether to follow the falling
bars (the same options as the command line).
*Tools* saves a clip or a frame of the original video, handy for showing someone a spot
that came out wrong. Pick a theme in the top-right corner: Midnight, Daylight, Sheet
Music, Neon Keys, or the playful Road Trip, Seaside Adventure, Fox Den and Fennec Dunes.

When started from `video2midi.bat` or `video2midi.pyw`, video2midi stops by itself a few
minutes after its page is closed. Otherwise press Ctrl+C or close its terminal. Starting
it again while it is running reuses the running one.

The classic desktop window (tkinter) is still there: `python -m video2midi --tk`.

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
| `--no-bars` | Time notes by the key lights alone, not by the bars falling onto the keys. |
| `--sensitivity X` | Above 1 catches fainter key lighting, below 1 is stricter. Default 1. |
| `--min-duration S` | Drop notes shorter than `S` seconds. Default 0.03. |
| `--hue-tolerance DEG` | How different two colours must be to count as separate hands. Default 30. |
| `--octave-shift N` | Move every note `N` octaves (see *Pitch* below). |
| `--keyboard-rows TOP BOTTOM` | Only look for the keyboard between these pixel rows. |
| `--bpm BPM` | Use this tempo instead of finding it in the music. |
| `--steady-tempo` | Find one tempo for the whole piece instead of following tempo changes. |
| `--grid 1/32\|1/16\|1/8\|1/4` | Snap notes to this note value (following the tempo). Default `off`: notes keep the times they were played at. |
| `--keep-intro` | Start the file at the start of the video instead of at the first note. |
| `--debug DIR` | Write `keyboard.png` (what was detected), `notes.png` (piano roll) and `info.txt`. |
| `--gui` | Open the browser window with these videos already opened. |
| `--tk` | Open the classic desktop window instead. |
| `--port N`, `--no-browser` | Port for the browser window (default 8732), and don't open a browser. |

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
6. **Struck again.** Renderers show a repeated key as one or two dark frames, and the new
   note starts on the first of them. When a key is struck again while its earlier note
   still sounds (overlapping notes, common in recorded performances), many renderers also
   darken it for a moment when the earlier note ends; that gap, which comes just as the
   earlier note's chord is released, is joined up rather than starting another note.
7. **Falling bars.** A band of pixel rows just above the keys, clear of the sparks at
   the key line, is sampled under every key in every frame. The speed the bars fall at is
   measured from one frame to the next, and the moment a bar reaches the keys is lined up
   with the key lights. Every sample is then a look at its key a known fraction of a frame
   later, and the votes of all the frames and rows that saw the same moment are pooled
   into a timeline with a quarter of a frame's resolution. Sparks, flares and glow do not
   fall with the bars, so they are outvoted. From the bars, notes get exact starts and
   ends (a key that glows on after release no longer stretches its note). Quick repeats
   of one key (1/32, 1/64), which the key lights blur together, are split at the seams
   between bars. Notes the key lights missed are added. Note names printed on the bars
   are learnt and ignored, and so is the edge of a neighbouring key's bar. A video with
   no bars, or bars that disagree with the key lights, is read from the key lights alone.
8. **Tempo.** The note onsets are matched against beat grids in 10-second windows, and
   the most likely tempo for each window is chained into sections with as few tempo
   changes as the music allows (a Viterbi pass). Where the tempo changes, the old and
   new sixteenth grids only meet now and then; the change goes on the meeting point
   that best fits the notes around it, a whole number of beats after the previous
   change and on a beat of the new tempo as its accents (bass notes, chords, held notes)
   say. After a fermata or a stretch of free time the count is picked up again from the
   accents. Then all the change points are fitted to the onsets together by least
   squares, so beats sit in the middle of the notes played on them. Bar lines go where
   the bass and chords come in: the file is in 4/4, with an odd bar (2/4, 3/4 or 5/4)
   where the downbeat moves, and a pickup gets the rest of its bar before it. Note times
   never depend on the tempo unless a grid is chosen: it only decides where beats and
   bars fall, so the file lines up with the music in notation software and DAWs. The
   file starts on the bar line of the first note (the intro is dropped).

## Pitch

The C nearest the middle of the keyboard is taken to be C4 (middle C). That is exact
for 88, 76, 61 and 49-key keyboards. For zoomed-in videos that show only part of the
keyboard it is usually right, because they tend to centre on middle C. If the result
is an octave off, use `--octave-shift 1` or `--octave-shift -1`.

## When a video doesn't convert well

Look at the *Check detection* step in the browser window, or run with `--debug out` and open
`out/keyboard.png`. Every key's sample area is outlined and the Cs are labelled.

- **Keyboard not found or found in the wrong place:** drag across it in the picture, or
  use `--keyboard-rows TOP BOTTOM`.
- **Missed notes:** raise `--sensitivity` (e.g. 1.5).
- **Ghost notes:** lower `--sensitivity` (e.g. 0.7) or raise `--min-duration`.
- **Hands merged into one track:** lower `--hue-tolerance`, or use `--split-at C4`
  if both hands share a colour.
- **Hands split into too many tracks:** raise `--hue-tolerance`, or use `--single-track`.

Known limits: the keyboard must be a flat, straight-on rendering (not camera footage
of a real piano), it must stay in one place for the whole video, and a note re-struck
with no visible gap between the two presses (neither a dark key nor a seam between its
falling bars) is read as one long note.

## Development

```
pip install -r requirements.txt pytest ruff
python -m pytest
ruff check . && ruff format --check .
```

The tests render synthetic videos with known notes, including full and cropped
keyboards, two hands, glow bleed, particles, watermarks, intros and low-contrast
colours, and check that every note comes back at the right time. `tests/test_server.py`
drives the browser window's server through a whole conversion.

The browser page is a React app in `frontend/`. Its built files are committed in
`video2midi/ui/`, so people running video2midi don't need Node.js. After changing it:

```
cd frontend
npm install
npm run build    # writes video2midi/ui/; commit the result
```

For live reloading, run `python -m video2midi --no-browser` and `npm run dev` side by side
and open http://localhost:5173.

The server (`video2midi/server.py`) uses only the Python standard library. It answers
only requests from its own page (it checks the `Host` and `Origin` headers), keeps its
files in a temporary folder and removes them when it stops.

Based on [svsdval/video2midi](https://github.com/svsdval/video2midi). GPL-3.0.
