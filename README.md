# video2midi

Turns falling-notes piano videos (Synthesia and look-alikes) into MIDI files.

Paste a YouTube link or drop in a video. video2midi finds the keyboard, reads the falling
bars and gives you a MIDI file with the left and right hand on separate tracks. It opens in
your web browser, but everything runs on your own computer.

![The result page: the video with every detected note outlined, playback controls and editing tools](docs/screenshot.png)

- **No setup per video.** The keyboard, the keys, the hand colours and the tempo are found for you.
- **Check it against the video.** Every note is outlined on top of the picture, and the ones the
  program was unsure of are marked.
- **Fix it on the spot.** Split, join, move, add or delete notes; the MIDI file updates as you go.
- **Play it back**, one hand at a time if you like, then download both hands or just one.
- **Come back later.** Every song you convert is saved with your fixes, ready to open again.

## Get started

You need [Python](https://www.python.org/downloads/) 3.9 or newer. On Windows, tick
**Add python.exe to PATH** while installing it.

1. On this page, choose **Code → Download ZIP**, and unzip it.
2. Start video2midi:
   - **Windows:** double-click `video2midi.bat`
   - **macOS:** double-click `video2midi.command`
   - **Linux:** run `./video2midi.command`

The first start installs the packages it needs, which takes a minute. Then it opens in your browser.

Installing [ffmpeg](https://ffmpeg.org/download.html) too is a good idea. Without it, downloaded
videos have no sound, and a few video formats can't be read.

## Convert a video

1. **Choose a video.** Drop in a file or paste a YouTube link.
2. **Check detection.** Each key should have a small box on it. If the keyboard is in the wrong
   place, drag across it in the picture. Choose how to split the hands, and whether to keep the
   exact timing or snap the notes to a grid (better for sheet music).
3. **Get the result.** Play it, look through it, and download the MIDI file.

### Read the result

The notes in the MIDI file are drawn as outlines over the video:

| You see | It means |
| --- | --- |
| A bar with an outline | The note was found |
| A bar without an outline | A note was missed |
| An outline without a bar | An extra note |
| A dashed amber outline | The program was unsure: select it to see why |

### Fix notes

Click a note to select it. Shift+click or drag a box to select several.

| Button | Key | What it does |
| --- | --- | --- |
| Correct | `K` | Clear the "unsure" mark and go to the next one |
| Split | `S` | Click where one note should become two |
| Join | `J` | Join it with the next note on the same key |
| Start / End | `[` `]` | Move that end of the note to where the bars meet the keys |
| Align | `C` | Line it up with the chord it belongs to |
| Add note | `A` | Click a bar that has no outline |
| Undo | `Ctrl+Z` | Take back the last fix |

`Space` plays and pauses, `,` and `.` step one frame (with `Shift`, one second), `N` goes to the
next note to check, and `O` hides the outlines. The **?** button lists every shortcut.

**Adjust and convert again** starts over from the video, so it drops your fixes. It asks first.

### Make it sound better

A video doesn't show how hard the keys were struck, or the pedal. Two switches under the download
button make an educated guess. They change only how the file sounds, never the notes, and take
effect at once:

- **Bring out the melody** (on) plays the tune louder than the rest and leans a little on the beat.
  Off, every note is equally loud.
- **Add a pedal** (off) holds the sustain pedal through each chord. Leave it off for sheet music.

### Your songs

Converted songs are listed on the start page, with your fixes and everything you can still undo.
Each keeps a copy of its video if you dropped it in or pasted a link, so the list shows how much
space they take. **Delete** removes a song and its copy; it never touches a video you opened from
your own folders with the command line.

They are kept in `video2midi/projects` in your system's folder for app data: `%LOCALAPPDATA%` on
Windows, `~/Library/Application Support` on macOS, `~/.local/share` on Linux. Set `VIDEO2MIDI_HOME`
to keep them somewhere else.

## Which videos work

The video needs:

- bars that fall at a steady speed (videos that only light up the keys don't work)
- a keyboard seen straight on that stays in one place

720p or better is best. At 360p, compression can erase the thin line between two quick repeats of
a note, and they come out as one long note.

## When something goes wrong

| Problem | Try |
| --- | --- |
| YouTube download fails | Use the update button the page offers, or download the video another way and drop in the file |
| Keyboard not found | Drag across the keyboard in the picture |
| Everything is an octave off | The **Octave** buttons, in *Check detection* |
| Notes are missing | Raise the sensitivity, in *More options* |
| There are extra notes | Lower the sensitivity, or raise the shortest note |
| Both hands are on one track | **Split at a key**, if both hands have the same colour |
| Too many tracks | Raise the colour difference between hands, or choose **One track** |

## Command line

To convert without the browser, or many videos at once:

```
pip install -r requirements.txt
python -m video2midi song.mp4
python -m video2midi videos/ -o midi/
```

| Option | What it does |
| --- | --- |
| `-o PATH` | Where to save: a `.mid` file, or a folder for several videos |
| `--start T` `--end T` | Convert only part of the video, e.g. `--start 0:15` |
| `--split-at C4` | Put notes below this one on a left-hand track |
| `--single-track` | Put everything on one track |
| `--grid 1/16` | Snap notes to a grid: `1/4`, `1/8`, `1/16` or `1/32` |
| `--sensitivity X` | Above 1 finds fainter bars, below 1 is stricter |
| `--octave-shift N` | Move everything up or down by octaves |
| `--bpm N` | Set the tempo instead of finding it |
| `--flat` | Make every note equally loud |
| `--pedal` | Add a sustain pedal |

`python -m video2midi --help` lists the rest. Without any video, it opens the browser page.

## How it works

Notes are read from the falling bars rather than from the keys lighting up, because the bars are
sharp and show exactly when each note starts and ends.

1. **Find the keyboard** in a clean picture averaged from the whole video, and name every key from
   the pattern of black keys (`scene.py`, `keyboard.py`).
2. **Measure how fast the bars fall** (`scene.py`).
3. **Rebuild the piano roll.** Each moment of the music is visible in dozens of frames as it falls.
   Taking the median of them all removes sparks, glow, hands and backgrounds (`roll.py`).
4. **Read the notes** off the clean roll: which keys are on, where repeated notes split, and which
   hand each belongs to by colour (`notes.py`).
5. **Find the tempo**, following slowdowns (`tempo.py`).
6. **Shape the sound** and write the file (`expression.py`, `midi.py`).

The comments in those files explain each step in detail.

## Development

```
pip install -r requirements.txt pytest pytest-xdist ruff
python -m pytest -n auto
ruff check . && ruff format --check .
```

**Changing how notes are found?** The tests say whether something broke; the benchmark says whether
it got better. It turns songs from `midis/` into videos in 16 styles and counts the mistakes. It
needs ffmpeg and takes several minutes the first time.

```
python tools/benchmark.py            # score every style
python tools/benchmark.py --shift 1  # the same styles with other songs
python tools/benchmark.py --help
```

**Changing the browser page?** It is a React app in `frontend/`. The built page is committed, so
users don't need Node.js: build it and commit `video2midi/ui/` with your change.

```
cd frontend
npm ci
npm run build
```

## Credits and license

Based on [svsdval/video2midi](https://github.com/svsdval/video2midi) by Valentin Sudakov (svsdval)
and its contributors, including Martin Rys and Reguel Wermelinger. Licensed under the
[GPL-3.0](LICENSE).
