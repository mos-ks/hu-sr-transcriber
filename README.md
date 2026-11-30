# Transcriber for Hungarian / Serbian interviews

Turns an interview recording into a text file with speaker labels. It handles people
switching between Hungarian and Serbian. Everything runs on your own laptop: recordings
are never uploaded anywhere.

**[Download the transcriber](https://github.com/mos-ks/hu-sr-transcriber/archive/refs/heads/main.zip)**

Needs Windows 10 or 11, about 5 GB of free disk space, and internet the first time only.

## Getting started (once)

1. Click the download link above. A file called `hu-sr-transcriber-main.zip` arrives
   in your Downloads folder.
2. Right-click that file and choose **Extract All...**. In the box at the top, type
   `C:\Transcriber` and click **Extract**.
   Do not extract to the Desktop, Documents or OneDrive.
3. A window opens showing `C:\Transcriber`. Double-click the folder
   `hu-sr-transcriber-main` inside it.
4. Double-click **2 - Transcribe - fast.bat**.
   The first time, it sets itself up before anything else. This needs internet and
   takes 5 to 20 minutes. It happens only once.
   If Windows warns about running the file, click **More info**, then **Run anyway**
   (or just **Run**).

## Transcribing a recording

1. Double-click **2 - Transcribe - fast.bat** and choose the recording.
   You can also drag one or more recordings onto that icon.
2. It asks how many people speak. For an interview with two people, just press Enter.
   Do not choose 1 for an interview: when the language changes, whole answers can go
   missing. If a third person only adds a few words now and then, still press Enter:
   counting them as a separate speaker makes the labels worse.
3. Leave the black window open. Keep the laptop plugged in with the lid open.
   A 1-hour interview can take 1.5 to 2 hours. The window shows how much time is left.
4. When it finishes, the transcript opens in Notepad. It is saved next to the recording
   as `<name of recording> - transcript (fast).txt` and looks like this:

   ```
   [00:00:03] Speaker 1: Jó napot kívánok, köszönöm, hogy eljött.

   [00:00:09] Speaker 2: Hvala vama na pozivu...
   ```

"Speaker 1" is whoever talks first (usually the interviewer). To put real names in, use
Edit > Replace (Ctrl+H) in Notepad. The time at the start of each paragraph shows where
it is in the recording, so you can find that spot and listen again.

## If there are too many mistakes

Try **3 - Transcribe - accurate but slow.bat** instead. It can do better on unclear
speech, but takes about twice as long. The first time, it downloads another 3 GB.

## Good to know

- Serbian is always written in Latin letters.
- When someone switches language in the middle of a turn, some words may come out wrong,
  translated or missing. Check those parts against the recording.
- Speaker labels can be wrong where people talk over each other, or for very short
  replies ("igen", "da"). Similar voices are harder to tell apart.
- MP3, M4A, WAV, OGG, phone recordings and even video files all work.
- **Updating:** nothing to do. Each time you start Transcribe, it fetches the newest
  version if there is one (without internet it just uses the one it has).
  Only for copies downloaded before 1 December 2026: download once more and extract to
  `C:\Transcriber` as before, choosing **Replace the files** when Windows asks.
- **Removing:** delete the `C:\Transcriber` folder.

## License

MIT, see [LICENSE](LICENSE).

---

## For developers

Target: a mid-range laptop such as a Ryzen 5 5500U (6 cores, Zen 2, AVX2, no VNNI),
no NVIDIA GPU, Windows 10 or 11. Users get the code through the download link above
(GitHub's archive of `main`); `.gitattributes` keeps dev-only files out of it.

| File | Purpose |
|---|---|
| `1 - Setup - run once.bat` | Downloads uv into `tools\`, Python 3.12 into `tools\python`, installs `requirements.txt` into `.venv`, downloads the models into `models\`. On success copies `requirements.txt` to `tools\installed-requirements.txt`. With the argument `auto` it skips the ALL DONE pause. Warns if run from inside a ZIP or from OneDrive. |
| `2 - Transcribe - fast.bat` / `3 - ...accurate but slow.bat` | If `requirements.txt` differs from the installed copy (first run, or after an update), run setup with `auto` first. Then `update.py`, setup again if the update changed `requirements.txt`, then `transcribe.py`. Everything after the update is one parenthesised block, because cmd reads a block in full before running it and the update may replace the `.bat` itself; dropped file names go through `!ARGS!` so a `)` in a name cannot break the block. Runs `transcribe.py` with `large-v3-turbo` / `large-v3`. Dropped files are passed through; with none, a tkinter file picker opens. |
| `transcribe.py` | All the logic. Settings are at the top. |
| `update.py` | Fetches GitHub's archive of `main` and replaces the top-level program files that differ. Never touches `tools\`, `models\`, `.venv` or transcripts. Offline: says so and carries on. Everything pushed to `main` reaches every user on their next start, so only push tested work. |
| `requirements.in` -> `requirements.txt` | Versions locked for Windows: `uv pip compile --python-platform x86_64-pc-windows-msvc --python-version 3.12 --no-header --no-annotate requirements.in -o requirements.txt` |

Never commit recordings or transcripts; `.gitignore` blocks the usual audio, video and
transcript names.

### Pipeline

1. Decode to 16 kHz mono (`faster_whisper.audio.decode_audio`).
2. Speaker turns: sherpa-onnx diarization (pyannote segmentation 3.0 + WeSpeaker
   ResNet34-LM) in a child process (`--diarize-to`). Window shift 0.25 when the speaker
   count is given, 0.1 when guessing (0.25 merged two of three voices in auto mode).
3. `plan_clips()`: one stretch of audio per speaker turn. Same speaker within 1.5 s is
   merged, turns under 1 s are read with the turn before, overlaps are split in the
   middle, 0.3 s padding.
4. faster-whisper 1.2.1, int8 CPU, beam 5, `multilingual=True`, `clip_timestamps` = the
   stretches, word timestamps. `RestrictLanguages` limits each window to hu or sr.
5. Each word goes to the speaker whose stretch it was read in, unless it lies only in
   another speaker's turn. New paragraph on speaker change or after about 60 s.
6. Serbian Cyrillic to Latin. Speakers numbered by first appearance.

With 1 speaker (or if diarization fails) steps 2 and 3 are skipped and faster-whisper's
own VAD windows are used.

### Test results (2026-11-30, Windows 11, Ryzen AI 9 HX 370, 12 threads)

Test audio: real speech mixed into fake interviews with known turns. Hungarian from a
LibriVox reading (one woman), Serbian from ParlaSpeech-RS (three men).

| Test | Result |
|---|---|
| Setup .bat on a clean folder | Passed, 6 min, 1.6 GB turbo + 31 MB speaker models |
| Auto setup from Transcribe (no marker) | Passed, then transcribed |
| From inside a ZIP (temp folder) | Message shown once, nothing downloaded |
| 2 speakers, 2:49, 9 turns | 9/9 turns present and labelled right. Serbian WER 3-20% |
| 3 speakers, guess mode, 2:16 | Found 3. 7/7 turns right. Serbian WER 11-29% |
| Accurate model, same 2:49 | 9/9 right, WER about the same as fast |
| 1 speaker on the interview | Drops every Serbian answer (see below) |
| Missing, damaged, silent file | Clear message, batch carries on |
| Real interview, 10 min, WhatsApp AAC (2026-12-01) | 9 min here. Serbian text good, dialect words off. 2 speakers: labels right except a third person's short interjections go to the interviewee. 3 speakers: two voices mixed, worse |

### Speed

| Measure | Value |
|---|---|
| One encoder pass (30 s window), 12 threads | 6.7 s, 76% of transcription time |
| Same, 6 threads, oneDNN limited to AVX2 | 15-24 s (noisy) |
| Fast model, whole pipeline, 2:49 audio | about 3.3 min |
| Accurate model, same | about 5.5 min |
| Diarization, known count / guess | 0.065x / 0.16x real time |

Estimate for the target laptop: 1.5 to 2 hours per hour of interview with the fast
model. Not measured there yet. Batching encoder passes gained only 12% on CPU.

### Gotchas (keep these)

- **Whisper skips the rest of a window after a language change.** When the decode ends
  with a single timestamp, faster-whisper seeks to the window end. A window that holds
  Hungarian then Serbian loses the Serbian. That is why turns are read one at a time,
  and why 1 speaker is not for interviews.
- **No default prompt hint.** A mixed HU/SR sentence in `hotwords` gave no gain and
  appeared in a transcript as invented speech. `HINT` is for names only.
- **PyAV 19 breaks faster-whisper 1.2.1** (`metadata_errors` removed). Keep `av>=18,<19`.
- **huggingface-hub 2.x:** models are fetched with `snapshot_download(cache_dir=models)`
  and loaded by path, so no internet after the first download. Byte progress bars only
  show on a real console (`disable=None` = TTY detection).
- **`RestrictLanguages` depends on faster-whisper 1.2.1 internals.** It wraps the
  CTranslate2 model; `detect_language` runs on every window. Croatian and Bosnian fold
  into Serbian. Recheck before upgrading.
- **Diarization runs in a child process** so sherpa-onnx's bundled onnxruntime DLL never
  meets the `onnxruntime` package that faster-whisper's VAD loads.
- **`.bat` rules:** CRLF (`.gitattributes`, also applied to GitHub's download archive)
  and ASCII. No `%~dp0` inside parenthesised blocks. `call "1 - Setup..."` fails (cmd
  cannot find a quoted name starting with a digit and space); use `call ".\1 - Setup..."`.
- **Windows console quirks:** redirected output is cp1252 unless reconfigured (done at
  import). `NUL` counts as a terminal, so `input()` must handle EOF.
- **Install location:** under `C:\Transcriber`. OneDrive would sync GBs, and CTranslate2
  may fail on non-ASCII paths (user names with accents).

### Open

- Run one real interview on the target laptop and replace the speed estimate with the
  measured time ("Done in ..." line).
