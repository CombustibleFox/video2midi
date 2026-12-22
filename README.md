# video2midi

Turn falling-notes piano videos into MIDI files: Synthesia and its many look-alikes, and
videos of a real piano filmed from above with the falling notes drawn over it. No setup
and no clicking on keys: give it a video and it finds the keyboard, works out which key is
which, reads the falling bars, and writes one MIDI track per hand colour.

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
`yt-dlp -f "bv*[height<=1080]+ba/b" URL`. Downloads keep their sound when
[ffmpeg](https://ffmpeg.org/download.html) is installed (YouTube serves the sound
separately, and ffmpeg joins the two); without it, video2midi downloads the picture alone.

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
   While the video converts, a **live preview** shows the frame being read (keys whose bar
   is reaching them are marked) next to a scrolling piano roll of the notes found so far, in the colours of the
   video, with how fast it is reading and roughly how long is left. It is a quick first
   pass; the finished notes are worked out once the whole video is read. Untick *Live
   preview* to hide it.
3. **Result.** Playback (Space plays and pauses, ←/→ skip 2 seconds), a button per track
   to hear it on its own, and two views: *Video*, shown first (below), and *Piano roll*,
   with beat and bar lines from the tempo written to the file. Download the whole MIDI
   file or a single track; files are named after the video. Like the MIDI file, the roll starts at the first note: the intro before
   it is trimmed off (untick *Start the file at the first note* to keep it). *Adjust and
   convert again* goes back to step 2 with everything kept.

   *Video* shows the video at the playhead with the MIDI file's notes drawn over it as
   outlines that fall with the video's own bars. A bar inside an outline is a note the file got right; a bar with no outline is a missed note;
   an empty outline is an extra one. Keys the file plays at that moment are filled in.
   The timeline under the picture covers the whole piece (amber ticks are notes to
   check): click or drag it to go anywhere. Below it, one toolbar plays and steps the video
   (a frame with the buttons or `,` and `.`, a second with `Shift`), steps through the notes
   to check and holds the eye (show or hide the outlines) and `?` (a legend and every
   shortcut). Press and hold on the picture to see the video without the outlines
   while you hold; `O` hides them until pressed again. Hover an outline to see its note;
   double-click it to go to the frame it starts in.
   Notes the detector was unsure of get a dashed amber outline, and the amber counter's
   arrows (or `N` and `Shift+N`) step from one to the next; picking one says why: found only by its key
   lighting up or by its printed name, split or joined by the key's light, shorter than
   two frames, a faint bar, or a key that hardly lit up while it played. A short note, or
   one found by its printed name, is not flagged when its key lit up with it: grace notes
   are short but right. On the reference videos these few percent of the notes hold most
   of the mistakes (all of Avatar's flagged ones; Undertale, with none, gets 6 flags).

   **Fixing notes.** Click an outline to pick it (Esc or a click away from the notes lets
   go). The line under the edit toolbar names it, its hand, its times and length, and why
   it was flagged. The toolbar's buttons never move (those that don't apply are greyed
   out; hover one for its shortcut): *Correct* (`K`) clears the amber flag and goes on to
   the next note to check. *Split* (`S`) then a click on the note splits it there (at the
   break in the bar nearest the click, when the picture shows one); `Shift+S` splits it at
   the dashed line where the bars meet the keys. *Join* (`J`) makes one note of it and the
   next note of the same key. *Start* and *End* (`[` / `]`) move that end to the line, so
   step the video until the place is on it. *Align* (`C`) starts the note with the chord it
   is struck with (the start most notes of other keys within 0.15 s share) and ends it
   with them if they end near it; hovering the button shows where. *Delete* removes it; to
   delete several at once, Shift+click them or drag a box across them first, and one
   Undo brings them all back. *Add note* (`A`) then a click on a bar with no outline adds
   it: its key, hand and length are read from the picture (best with the whole bar above
   the line). Times snap to the grid picked for
   the conversion. Every fix rewrites the MIDI file at once, downloads included, and
   *Undo* (`Ctrl+Z`) takes fixes back one at a time. *Adjust and convert again* starts
   over from the video and asks first, as it loses the fixes.

*More options* holds sensitivity, shortest note, colour difference between hands, part
of the video, a fixed tempo instead of the one found in the music, whether to follow tempo
changes and whether the file starts at the first note (the same options as the command
line).
*Tools* saves the whole video (as downloaded), a clip or a frame of it, handy for showing
someone a spot that came out wrong. Pick a theme in the top-right corner: Midnight, Daylight, Sheet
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
| `--sensitivity X` | Above 1 catches fainter bars, below 1 is stricter. Default 1. |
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

Notes are read from the falling bars, not from the keys lighting up: the bars are drawn by
the renderer, sharp and in the hand's colour, while lit keys glow, flicker, are covered by
hands on a real piano and blur quick repeats together. Where the keys' lights do follow the
bars closely, they help tell repeated notes apart (step 6).

1. **Find the keyboard.** Frames from across the video are merged into a per-pixel
   median, which erases falling notes, glow and particles; single frames are tried too.
   The row band with many narrow, evenly sized dark runs is the black keys; the bright
   band under it is the white keys. A keyboard is only accepted where the frames it is
   seen in really look like it, so a long intro or title card does not fool it, and never
   one with more keys than MIDI has notes (the row of note names some tutorials print along
   the white keys looks like a keyboard of hundreds of tiny keys). Filmed
   keyboards (hands, reflections, a slight blur) are found the same way.
2. **Map the keys.** A regular grid of white keys is fitted to the separator lines
   between them (or to the black keys when there are no lines). The gaps with no black
   key are E–F and B–C, which names every key. A white key cut off at the edge of the
   frame still counts.
3. **Measure the fall.** Runs of consecutive frames from across the video are compared
   to find how fast the bars fall, in pixels per second, and which band of rows above the
   keyboard moves rigidly with them (the rows of sparks, glow, hands, logos and text
   that stay put are left out). The speed is then measured again over most of the fall: being
   1% off is several pixels by the top of the picture, enough to blur away the thin lines
   between repeated notes. Each frame is kept only as the edges of what moves above
   the keys: hundreds of whole frames would take gigabytes.
4. **Rebuild the piano roll.** A pixel *d* rows above the keys in the frame shown at time
   *t* shows what reaches the keys at *t + d / speed*. So every row of the band, in every
   frame, is a look at some moment of the music, and each moment is seen in dozens of
   frames as its bars fall through the band. The median of all those looks is kept, in
   narrow cells across the keyboard (eight per white key): sparks, smoke, aurora
   backgrounds and hands do not fall with the bars and are outvoted. What remains is a
   clean piano roll with one row per pixel the bars fall.
5. **Find the bars.** Every cell is compared with the background behind the bars (CIE
   Lab), learnt over time and for each cell, so lines drawn behind the bars and uneven
   lighting cancel out. The threshold is learnt from the video, from the dimmest kind of bar in
   it, so a dark hand beside a bright one is not lost. Hollow, outlined bars are
   filled in. How wide the bars are against the keys is learnt too, and the bars present
   in each row are worked out key by key (a Viterbi pass along the keyboard), so the
   glow at a bar's edge or a neighbour's bar is not taken for another note. Glow that
   fills the gaps between the bars of a chord is told apart by colour: it is weaker than
   the bar beside it and darker or more saturated. A black key whose lane is lit only by
   the white bar beside it and that bar's glow is not taken for a note either.
6. **Notes.** Each key's bar becomes a note, from the moment it reaches the keys to the
   moment its top passes. Note names printed on bars do not break them, even names as wide
   as a black key's bar with a dark outline that crosses it like the border between two
   bars: letters make the bar uneven across, a border or a gap does not, and a name is
   never taller than about a key's width. Quick repeats of one key (1/32, 1/64) are split
   at the outline, dark seam or glow-filled gap between their bars (a bright line, where bars
   are drawn as outlines only), or where the bars' rounded corners meet and nick both edges of
   the bar at once. How deep such a line must be follows how even the bars are, so faint lines
   count on plain bars. Most renderers also let a key go dark, if only for a frame, before
   it is struck again: if a video's key lights agree with its bars (90% of the time, away
   from the bars' ends), a bar whose key goes dark in the middle is cut at the dimmest rows
   there. Very short notes hidden under their names are still found. Some tutorials print
   every note's name at the bottom of its bar; once most bars start with a name, a name is
   taken as the start of a note: a bar is cut where a name sits inside it (a note struck
   again with no gap to see, the name hiding even the bars' rounded corners; a name just
   above where a bar starts is that bar's own, over its rounded bottom, and so is one that
   runs up to the bar's top; a letter open in the middle, like a C, is still one name), and a note
   starts at the bottom of its name where the letters dim a dark bar. In such a video, a
   bar shorter than a name with no name on it is something else falling past the keys (the
   marker that comes with a new key signature) and is dropped; only on the keys whose bars
   carry names, as some videos name the white keys' notes only. Things
   that fade in rather than arrive with a sharp edge, and bursts where dozens of keys
   start at once (a scene change or flash), are dropped. So is whatever starts after the
   last frame that shows the keys: it never reached them (and where the video goes on to
   an end screen, it is often that screen's text fading in over the last frames). Chord
   notes that start within a couple of pixels of each other start together.
7. **Separate the hands.** The colours of the bars are clustered by hue. Hands in two
   shades of one hue, or white and a pale tint, are told apart in the CIE Lab colour plane
   (not when the darker shade is just the black keys). A video that changes its colours on
   the way (a new theme for a new section) is split where the colours change, and the hands
   are told apart in each part. Tracks are ordered from lowest to highest, so two colours
   become *Left hand* and *Right hand*.
8. **Tempo.** The note onsets are matched against beat grids in 10-second windows, and
   the most likely tempo for each window is chained into sections with as few tempo
   changes as the music allows (a Viterbi pass). Where the tempo changes, the old and
   new sixteenth grids only meet now and then; the change goes on the meeting point
   that best fits the notes around it, a whole number of beats after the previous
   change and on a beat of the new tempo as its accents (bass notes, chords, held notes)
   say. After a fermata or a stretch of free time the count is picked up again from the
   accents. Then all the change points are fitted to the onsets together by least
   squares, so beats sit in the middle of the notes played on them. Sections have one
   tempo each, so a slowdown (ritardando) would come out as a step and leave the count a
   fraction of a beat off after it; so last of all the beats are followed one by one (a
   second Viterbi pass over beat times): each beat lands on the notes, long notes and
   chords most of all, and is about as long as the one before, so gradual slowdowns are
   cheap and half-beat jumps are not. The section tempos keep quarter notes quarter notes
   and decide where the notes leave it open; the beats are written as as few tempo
   changes as follow them within a few hundredths of a beat. Bar lines go where
   the bass and chords come in: the file is in 4/4, with an odd bar (2/4, 3/4 or 5/4)
   where the downbeat moves, and a pickup gets the rest of its bar before it. Note times
   never depend on the tempo unless a grid is chosen: it only decides where beats and
   bars fall, so the file lines up with the music in notation software and DAWs. When
   snapping, note ends allow for the bars being drawn a little shorter than their notes
   (if the ends all fall the same fraction of a step early, as in music written on a
   grid), so a video made from a MIDI file gives back its notes and lengths exactly. The
   file starts on the bar line of the first note (the intro is dropped).

The big steps work through the video and the roll a block at a time, and memory is handed
back to the system after each conversion, so converting one video after another in the
same window does not pile up memory: a 3½-minute 1080p video peaks at about 1.2 GB.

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

Known limits: the video needs falling bars (a video that only lights keys up is not
read), the keyboard must be seen straight on and stay in one place for the whole video,
and the bars must fall at a steady speed. A note re-struck with no visible seam between
its two bars is read as one long note unless the key's light shows the break, and a black key's bar that starts on top of a
neighbouring white key's bar of the same colour can be missed. Where only a note or two
falls every few seconds, nothing says how many beats went by, so the beat count (and the
bar lines after it) can come out a beat or two away from how the music was written.

## Development

```
pip install -r requirements.txt pytest ruff
python -m pytest
ruff check . && ruff format --check .
```

The tests render synthetic videos with known notes, including full and cropped
keyboards, two hands, outlined bars, glow bleed, particles, watermarks, intros and
low-contrast colours, and check that every note comes back at the right time. `tests/test_server.py`
drives the browser window's server through a whole conversion.

`python tools/benchmark.py` measures note detection instead of testing it: it renders passages of
the songs in `midis/` in 16 styles (one colour, glow and sparks, printed names, hollow bars, dim
bars, 360p, 60 fps, hands over the keys...), squeezes them through H.264 as a video site does
(this needs ffmpeg), and counts the notes missed, added and given to the wrong hand. Run it before and after
changing how notes are found; `--misses` lists every mistake, `--rolls` is much faster when only
`notes.py` changed, and `--shift 1` (or 2, 3...) pairs the styles with other songs, to check that a
change was not just fitted to the ones above.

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
