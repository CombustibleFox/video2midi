# <img src="frontend/src/logo.svg" width="32" height="32" alt=""> video2midi

Converts falling-notes piano videos (Synthesia and similar) to MIDI. It runs on your computer and
opens in your browser.

![The result page](docs/screenshot.png)

- Finds the keyboard, notes, hands and tempo automatically
- Outlines every note over the video, and marks the ones it's unsure of
- Lets you fix notes and play them back
- Saves your songs

## Install

You need [Python](https://www.python.org/downloads/) 3.9 or newer. On Windows, tick
**Add python.exe to PATH** in the installer.

1. Choose **Code → Download ZIP** on this page, and unzip it.
2. Start it:
   - **Windows:** double-click `video2midi.bat`
   - **macOS:** double-click `video2midi.command`
   - **Linux:** run `./video2midi.command`

The first start takes about a minute.

[ffmpeg](https://ffmpeg.org/download.html) is optional. Without it, downloaded videos have no sound
and some video formats can't be read.

## Use

1. **Choose video.** Drop in a file or paste a YouTube link.
2. **Check detection.** Every key should have a box on it. If not, drag across the keyboard.
3. **Result.** Check the notes and download the MIDI file.

For sheet music, set **Timing** to 1/32 or 1/16 in step 2.

### Check the notes

| You see | Meaning |
| --- | --- |
| Bar with an outline | Found |
| Bar without an outline | Missed |
| Outline without a bar | Extra |
| Dashed outline | Unsure |

### Fix the notes

Click a note to select it. Shift+click or drag to select several.

| Button | Key | Action |
| --- | --- | --- |
| Correct | `K` | Mark as correct |
| Split | `S` | Split where you click |
| Join | `J` | Join with the next note on the same key |
| Start / End | `[` `]` | Move the start or end to the keyboard line |
| Align | `C` | Align with its chord |
| Add note | `A` | Add a note to the bar you click |
| Undo | `Ctrl+Z` | Undo the last fix |

The **?** button lists all shortcuts. **Convert again** discards your fixes.

### Sound

The app plays a recorded grand piano. MIDI files contain no sound, so they sound different in other
programs.

**Pedal** adds a sustain pedal to the playback and the file. It's a guess, because videos don't show
the pedal. Leave it off for sheet music.

### Saved songs

Songs are saved with their fixes in `video2midi/projects`, inside:

- **Windows:** `%LOCALAPPDATA%`
- **macOS:** `~/Library/Application Support`
- **Linux:** `~/.local/share`

Set `VIDEO2MIDI_HOME` to use another folder. Deleting a song also deletes the app's copy of its video.

## Supported videos

- Bars must fall at a steady speed. Videos that only light up the keys don't work.
- The keyboard must be seen straight on and stay in place.
- Use 720p or better. At 360p, fast repeated notes can merge.

## Troubleshooting

| Problem | Solution |
| --- | --- |
| YouTube download fails | Use the update button, or download the video another way |
| Keyboard not found | Drag across it in the picture |
| Wrong octave | Change **Octave** in step 2 |
| Missing notes | Raise the sensitivity in **More options** |
| Extra notes | Lower the sensitivity, or raise the shortest note |
| Both hands on one track | Choose **Split at a key** |
| Too many tracks | Raise the hand colour difference, or choose **One track** |

## Command line

```
pip install -r requirements.txt
python -m video2midi song.mp4
python -m video2midi videos/ -o midi/
```

| Option | Action |
| --- | --- |
| `-o PATH` | Output file, or folder for several videos |
| `--start T` `--end T` | Convert part of the video, e.g. `--start 0:15` |
| `--split-at C4` | Put notes below this one on a left-hand track |
| `--single-track` | Put all notes on one track |
| `--grid 1/16` | Snap notes to `1/4`, `1/8`, `1/16` or `1/32` |
| `--sensitivity X` | Above 1 finds more notes, below 1 fewer |
| `--octave-shift N` | Shift by octaves |
| `--bpm N` | Set the tempo |
| `--pedal` | Add a sustain pedal |

`--help` lists the rest.

## How it works

1. Find the keyboard and name its keys (`scene.py`, `keyboard.py`).
2. Measure how fast the bars fall (`scene.py`).
3. Combine all frames into one clean piano roll. Each bar is seen in dozens of frames, so the median
   removes sparks, glow and hands (`roll.py`).
4. Read the notes and hands from the roll (`notes.py`).
5. Find the tempo (`tempo.py`).
6. Write the file (`pedal.py`, `midi.py`).

## Development

```
pip install -r requirements.txt pytest pytest-xdist ruff
python -m pytest -n auto
ruff check . && ruff format --check .
```

If you change the detection, run the benchmark. It counts mistakes on test videos made from `midis/`
in 16 styles, and needs ffmpeg.

```
python tools/benchmark.py
```

If you change the page in `frontend/`, build it and commit `video2midi/ui/` too.

```
cd frontend
npm ci
npm run build
```

## Credits

Based on [svsdval/video2midi](https://github.com/svsdval/video2midi) by Valentin Sudakov (svsdval)
and contributors, including Martin Rys and Reguel Wermelinger. License: [GPL-3.0](LICENSE).

Piano sound: [Salamander Grand Piano V3](https://archive.org/details/SalamanderGrandPianoV3) by
Alexander Holm, [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/), shortened.
