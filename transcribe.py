"""
Offline transcriber for Hungarian / Serbian (mixed) interviews, with speaker labels.

How it's meant to be used (Windows):
  * Double-click "2 - Transcribe - fast.bat" and pick a recording, or
  * drag one or more recordings onto that icon.
A text file "<recording> - transcript (fast).txt" appears next to the recording:

    [00:00:03] Speaker 1: Jó napot kívánok, köszönöm, hogy eljött.

    [00:00:09] Speaker 2: Hvala vama na pozivu. ...

Everything runs on this computer; nothing is uploaded anywhere.
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
MODELS_DIR = HERE / "models"
DIARIZATION_DIR = MODELS_DIR / "speakers"
FALLBACK_OUT_DIR = HERE / "transcripts"
SAMPLE_RATE = 16000

# ---------------------------------------------------------------------------
# Settings you may want to change
# ---------------------------------------------------------------------------

# Languages the recordings contain. Every ~30 seconds of speech is assigned to
# whichever group sounds most likely. Codes in each list are merged into the
# group (Whisper often mistakes Serbian for Croatian or Bosnian).
LANGUAGE_GROUPS = {
    "hu": ["hu"],
    "sr": ["sr", "hr", "bs"],
}

# Names or unusual words that come up often, shown to the model for every
# stretch of audio, e.g. "Szabadka, Subotica, Topolya". Leave empty unless needed:
# where the audio is unclear the model can copy these words into the transcript.
# (A mixed Hungarian/Serbian sample sentence here did not help in tests, and
# turned up in the transcript as if someone had said it.)
HINT = ""

# Convert any Serbian Cyrillic in the output to Latin script (Ш -> Š, Љ -> Lj...).
SERBIAN_TO_LATIN = True

# Speakers: the number suggested when the program asks (an interview is usually 2),
# and how they are named in the transcript ("Speaker 1", "Speaker 2", ...).
DEFAULT_SPEAKERS = 2
SPEAKER_LABEL = "Speaker"

# Only used when the number of speakers is "not sure": a higher value makes the
# program more willing to treat two voices as the same person.
AUTO_SPEAKER_THRESHOLD = 0.5

# When one person talks for a long time, start a new paragraph after about this
# many seconds (at the end of a sentence).
PARAGRAPH_SECONDS = 60

# Also write a subtitle file (.srt) next to the transcript.
WRITE_SRT = False

MODELS = {
    # name on the command line: (label used in file names, download size, model)
    "large-v3-turbo": ("fast", "1.6 GB", "mobiuslabsgmbh/faster-whisper-large-v3-turbo"),
    "large-v3": ("accurate", "3 GB", "Systran/faster-whisper-large-v3"),
}

# Speaker recognition models (pyannote segmentation + WeSpeaker voice
# fingerprints, converted to ONNX by the sherpa-onnx project).
SPEAKER_MODELS = {
    "segmentation": (
        "pyannote-segmentation-3.0.onnx",
        "https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-segmentation-models/"
        "sherpa-onnx-pyannote-segmentation-3-0.tar.bz2",
    ),
    "embedding": (
        "wespeaker-voxceleb-resnet34-LM.onnx",
        "https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/"
        "wespeaker_en_voxceleb_resnet34_LM.onnx",
    ),
}

AUDIO_TYPES = "*.mp3 *.m4a *.wav *.ogg *.opus *.flac *.aac *.wma *.amr *.mp4 *.mov *.webm *.mkv"

# ---------------------------------------------------------------------------

# With speaker labels, each person's turn is read on its own. Whisper picks one
# language per 30 s window and skips the rest of a window when the language
# changes inside it, which drops whole answers in a two-language interview.
MERGE_GAP = 1.5  # same speaker after a pause up to this long (s): read as one stretch
MIN_TURN = 1.0  # shorter turns ("igen", "da") are read together with the turn before
CLIP_PAD = 0.3  # extra audio (s) around each stretch so word edges are not cut

os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")

# Redirected output defaults to cp1252 on Windows, which cannot encode Đ, ć, ő...
for _stream in (sys.stdout, sys.stderr):
    if _stream is not None and hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)


class RestrictLanguages:
    """Wraps the Whisper model so language detection can only answer with the
    groups in LANGUAGE_GROUPS. Everything else is passed straight through."""

    def __init__(self, model, groups):
        self._model = model
        self._groups = groups
        self.last_language = None

    def __getattr__(self, name):
        return getattr(self._model, name)

    def detect_language(self, *args, **kwargs):
        restricted = []
        for lang_probs in self._model.detect_language(*args, **kwargs):
            probs = dict(lang_probs)
            scored = [
                (f"<|{code}|>", sum(probs.get(f"<|{m}|>", 0.0) for m in members))
                for code, members in self._groups.items()
            ]
            total = sum(p for _, p in scored) or 1.0
            scored = sorted(((t, p / total) for t, p in scored), key=lambda x: -x[1])
            restricted.append(scored)
        if restricted:
            self.last_language = restricted[0][0][0][2:-2]
        return restricted


_CYR = {
    "А": "A", "Б": "B", "В": "V", "Г": "G", "Д": "D", "Ђ": "Đ", "Е": "E", "Ж": "Ž",
    "З": "Z", "И": "I", "Ј": "J", "К": "K", "Л": "L", "Љ": "Lj", "М": "M", "Н": "N",
    "Њ": "Nj", "О": "O", "П": "P", "Р": "R", "С": "S", "Т": "T", "Ћ": "Ć", "У": "U",
    "Ф": "F", "Х": "H", "Ц": "C", "Ч": "Č", "Џ": "Dž", "Ш": "Š",
}
_CYR.update({k.lower(): v.lower() for k, v in list(_CYR.items())})


def serbian_to_latin(text):
    out = []
    for i, ch in enumerate(text):
        lat = _CYR.get(ch)
        if lat is None:
            out.append(ch)
            continue
        # Љ/Њ/Џ inside an ALL-CAPS word become LJ/NJ/DŽ rather than Lj/Nj/Dž.
        if len(lat) == 2 and ch.isupper():
            nxt = text[i + 1] if i + 1 < len(text) else ""
            prv = text[i - 1] if i > 0 else ""
            if nxt.isupper() or (not nxt.isalpha() and prv.isupper()):
                lat = lat.upper()
        out.append(lat)
    return "".join(out)


def hms(seconds):
    seconds = int(seconds)
    return f"{seconds // 3600:02d}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"


def srt_time(seconds):
    ms = int(round(seconds * 1000))
    h, m, s = ms // 3600000, ms % 3600000 // 60000, ms % 60000 // 1000
    return f"{h:02d}:{m:02d}:{s:02d},{ms % 1000:03d}"


def minutes_text(seconds):
    if seconds < 60:
        return "less than a minute"
    m = round(seconds / 60)
    return "1 minute" if m == 1 else f"{m} minutes"


def time_left_text(seconds):
    return "less than a minute left" if seconds < 60 else f"about {minutes_text(seconds)} left"


def physical_cores():
    return max(1, (os.cpu_count() or 2) // 2)


def keep_computer_awake():
    """Stop Windows from going to sleep while we work (closing the lid still will)."""
    if sys.platform == "win32":
        try:
            import ctypes

            ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
            ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
        except Exception:
            pass


def pick_files():
    try:
        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        files = filedialog.askopenfilenames(
            title="Choose the recording(s) to transcribe",
            filetypes=[("Audio / video", AUDIO_TYPES), ("All files", "*.*")],
        )
        root.destroy()
        return list(files)
    except Exception:
        print("Could not open the file picker.")
        print("Instead, drag a recording onto the Transcribe icon.")
        return []


def ask_num_speakers():
    if not sys.stdin or not sys.stdin.isatty():
        return DEFAULT_SPEAKERS
    print()
    print("How many different people speak in the recording?")
    print(f"  Press Enter for {DEFAULT_SPEAKERS}, or type a number.")
    print("  0 = not sure, let the computer guess.")
    print("  1 = only one person talks (no speaker labels). Not for interviews:")
    print("      when the language changes, whole answers can go missing.")
    while True:
        try:
            answer = input("> ").strip()
        except EOFError:  # NUL counts as a terminal on Windows but has no input
            print()
            return DEFAULT_SPEAKERS
        if not answer:
            return DEFAULT_SPEAKERS
        if answer.isdecimal() and int(answer) <= 10:
            return int(answer)
        print("Please type a number, for example 2.")


# ---------------------------------------------------------------------------
# Speech-to-text model
# ---------------------------------------------------------------------------


def load_model(name):
    label, size, repo = MODELS[name]

    import huggingface_hub

    fetch = dict(
        repo_id=repo,
        cache_dir=str(MODELS_DIR),
        allow_patterns=["config.json", "preprocessor_config.json", "model.bin",
                        "tokenizer.json", "vocabulary.*"],
    )
    try:  # already downloaded? then no internet is needed
        path = Path(huggingface_hub.snapshot_download(local_files_only=True, **fetch))
        complete = all((path / f).is_file() for f in ("model.bin", "config.json", "tokenizer.json"))
    except Exception:
        complete = False
    if not complete:
        print(f"Downloading the '{label}' speech model ({size}). This happens only once...")
        path = Path(huggingface_hub.snapshot_download(**fetch))

    print(f"Loading the '{label}' speech model...")
    from faster_whisper import WhisperModel

    model = WhisperModel(str(path), device="cpu", compute_type="int8", cpu_threads=physical_cores())
    model.model = RestrictLanguages(model.model, LANGUAGE_GROUPS)
    return model


def try_load_model(name):
    try:
        return load_model(name)
    except Exception as e:
        print()
        print(f"Could not get the speech model ready: {type(e).__name__}: {e}")
        print("The first time, this needs an internet connection. Check it and try again.")
        if not str(HERE).isascii():
            print("If it keeps failing, move this folder to C:\\Transcriber and try again.")
        return None


# ---------------------------------------------------------------------------
# Speaker recognition ("who spoke when")
# ---------------------------------------------------------------------------


def download(url, dest):
    import urllib.request

    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    total = 0
    with urllib.request.urlopen(url, timeout=60) as resp, open(part, "wb") as f:
        total = int(resp.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = resp.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            if total:
                print(f"\r  {done * 100 // total}%", end="", flush=True)
    if total:
        print()
    part.replace(dest)


def ensure_speaker_models():
    """Download the two small speaker models (about 35 MB) if they're missing."""
    import tarfile

    paths = {}
    for kind, (name, url) in SPEAKER_MODELS.items():
        dest = DIARIZATION_DIR / name
        if not dest.is_file():
            print(f"Downloading the speaker {kind} model...")
            if url.endswith(".tar.bz2"):
                archive = DIARIZATION_DIR / (name + ".tar.bz2")
                download(url, archive)
                part = dest.with_name(dest.name + ".part")
                with tarfile.open(archive, "r:bz2") as tar:
                    member = next(m for m in tar.getmembers() if m.name.endswith("/model.onnx"))
                    with tar.extractfile(member) as src, open(part, "wb") as out:
                        out.write(src.read())
                part.replace(dest)
                archive.unlink()
            else:
                download(url, dest)
        paths[kind] = dest
    return paths


def run_diarization(audio_path, num_speakers, out_json):
    """Runs in its own process (see find_speakers). Writes [[start, end, speaker], ...]."""
    import sherpa_onnx
    from faster_whisper.audio import decode_audio  # doesn't load Whisper's own ONNX runtime

    paths = ensure_speaker_models()
    threads = physical_cores()
    # A known speaker count tolerates coarser steps (2.4x faster, same result in
    # tests); guessing the count needs the fine default or it merges voices.
    window_shift = 0.25 if num_speakers > 1 else 0.1
    config = sherpa_onnx.OfflineSpeakerDiarizationConfig(
        segmentation=sherpa_onnx.OfflineSpeakerSegmentationModelConfig(
            pyannote=sherpa_onnx.OfflineSpeakerSegmentationPyannoteModelConfig(
                model=str(paths["segmentation"]), window_shift_ratio=window_shift
            ),
            num_threads=threads,
        ),
        embedding=sherpa_onnx.SpeakerEmbeddingExtractorConfig(
            model=str(paths["embedding"]), num_threads=threads
        ),
        clustering=sherpa_onnx.FastClusteringConfig(
            num_clusters=num_speakers if num_speakers > 1 else -1,
            threshold=AUTO_SPEAKER_THRESHOLD,
        ),
        min_duration_on=0.3,
        min_duration_off=0.5,
    )
    if not config.validate():
        raise RuntimeError("the speaker models could not be loaded")
    diarizer = sherpa_onnx.OfflineSpeakerDiarization(config)
    samples = decode_audio(str(audio_path), sampling_rate=diarizer.sample_rate)

    shown = -10

    def progress(done, total):
        nonlocal shown
        pct = done * 100 // max(total, 1)
        if pct >= shown + 10:
            shown = pct
            print(f"      ... {pct}%", flush=True)
        return 0  # 0 = keep going

    result = diarizer.process(samples, callback=progress).sort_by_start_time()
    turns = [[r.start, r.end, r.speaker] for r in result]
    Path(out_json).write_text(json.dumps(turns), encoding="utf-8")


def find_speakers(audio_path, num_speakers):
    """Who speaks when, as a list of (start, end, "Speaker N"), sorted by start.

    The work happens in a separate process so the speaker models' ONNX runtime
    can never clash with the one the speech model uses."""
    fd, tmp = tempfile.mkstemp(suffix=".json")
    os.close(fd)
    try:
        cmd = [sys.executable, str(Path(__file__).resolve()),
               "--diarize-to", tmp, "--speakers", str(num_speakers), str(audio_path)]
        subprocess.run(cmd, check=True)
        raw = json.loads(Path(tmp).read_text(encoding="utf-8"))
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass

    # Number speakers in order of appearance: whoever talks first is "Speaker 1".
    names = {}
    turns = []
    for start, end, spk in raw:
        if spk not in names:
            names[spk] = f"{SPEAKER_LABEL} {len(names) + 1}"
        turns.append((start, end, names[spk]))
    return turns


class SpeakerTimeline:
    """Answers "who was speaking between these two times?" for words that
    arrive in (roughly) chronological order."""

    def __init__(self, turns):
        self.turns = turns
        self.next = 0
        self.active = []

    def speaker_at(self, start, end, expected=None):
        """`expected` is whose turn is being read; it wins unless the word lies
        only in someone else's turn (a short reply said over the other person)."""
        while self.next < len(self.turns) and self.turns[self.next][0] <= end:
            self.active.append(self.turns[self.next])
            self.next += 1
        self.active = [t for t in self.active if t[1] >= start - 30]

        overlaps = {}
        for t_start, t_end, who in self.active:
            overlap = min(t_end, end) - max(t_start, start)
            if overlap > 0:
                overlaps[who] = overlaps.get(who, 0.0) + overlap
        if expected in overlaps or (expected and not overlaps):
            return expected
        if overlaps:
            return max(overlaps, key=overlaps.get)

        # The word falls in a gap between turns: take the nearest one.
        nearby = self.active + self.turns[self.next:self.next + 1]
        if not nearby:
            return None
        mid = (start + end) / 2
        return min(nearby, key=lambda t: min(abs(mid - t[0]), abs(mid - t[1])))[2]


def plan_clips(turns, duration):
    """Splits the recording into stretches of one speaker each, [(start, end, speaker)],
    for the speech model to read one at a time."""
    clips = []
    for start, end, who in turns:
        if clips:
            last = clips[-1]
            if end <= last[1]:
                continue  # said entirely over the other person's turn
            if start - last[1] <= MERGE_GAP and (who == last[2] or end - start < MIN_TURN):
                last[1] = end
                continue
            if start < last[1]:  # talking over each other: split the overlap
                start = last[1] = (start + last[1]) / 2
        clips.append([start, end, who])
    if (len(clips) > 1 and clips[0][1] - clips[0][0] < MIN_TURN
            and clips[1][0] - clips[0][1] <= MERGE_GAP):
        clips[1][0] = clips.pop(0)[0]

    padded = []
    for i, (start, end, who) in enumerate(clips):
        lo = (clips[i - 1][1] + start) / 2 if i else 0.0
        hi = (end + clips[i + 1][0]) / 2 if i + 1 < len(clips) else duration
        padded.append((max(start - CLIP_PAD, lo), min(end + CLIP_PAD, hi), who))
    return padded


# ---------------------------------------------------------------------------
# Writing the transcript
# ---------------------------------------------------------------------------


class TurnWriter:
    """Collects words into paragraphs: a new paragraph whenever the speaker
    changes, or after about a minute of one person talking."""

    def __init__(self, out, srt_entries):
        self.out = out
        self.srt = srt_entries
        self.parts = []
        self.speaker = None
        self.start = self.end = 0.0
        self.wrote_any = False

    def add(self, start, end, text, speaker):
        if self.parts:
            sentence_ended = self.parts[-1].rstrip().endswith((".", "?", "!", "…"))
            too_long = start - self.start > PARAGRAPH_SECONDS and sentence_ended
            if speaker != self.speaker or too_long:
                self.flush()
        if not self.parts:
            self.speaker, self.start = speaker, start
        self.parts.append(text)
        self.end = end

    def flush(self):
        text = " ".join("".join(self.parts).split())
        self.parts = []
        if SERBIAN_TO_LATIN:
            text = serbian_to_latin(text)
        if not text:
            return
        self.wrote_any = True
        who = f"{self.speaker}: " if self.speaker else ""
        line = f"[{hms(self.start)}] {who}{text}"
        print(line)
        print()
        self.out.write(line + "\n\n")
        self.out.flush()
        self.srt.append((self.start, self.end, who + text))


def output_paths(audio, label):
    base = f"{audio.stem} - transcript ({label})"
    for folder in (audio.parent, FALLBACK_OUT_DIR):
        try:
            folder.mkdir(parents=True, exist_ok=True)
            probe = folder / (base + ".tmp")
            probe.write_text("", encoding="utf-8")
            probe.unlink()
            return folder / (base + ".txt"), folder / (base + ".srt")
        except OSError:
            continue
    raise OSError("Could not find a folder to save the transcript in.")


def transcribe_file(model, audio, label, num_speakers):
    from faster_whisper.audio import decode_audio

    print()
    print("=" * 70)
    print(f"Transcribing: {audio.name}")
    print("=" * 70)

    txt_path, srt_path = output_paths(audio, label)
    partial = txt_path.with_name(txt_path.stem + " - IN PROGRESS.txt")

    started = time.time()
    try:
        samples = decode_audio(str(audio), sampling_rate=SAMPLE_RATE)
    except Exception as e:
        raise RuntimeError("this file could not be read as a recording (is it damaged?)") from e
    duration = len(samples) / SAMPLE_RATE
    print(f"Length: {hms(duration)}. You can minimise this window; don't close it.")

    timeline = None
    if num_speakers != 1:
        print()
        print("Step 1 of 2: working out who speaks when...")
        try:
            turns = find_speakers(audio, num_speakers)
            if turns:
                timeline = SpeakerTimeline(turns)
                print(f"Found {len({t[2] for t in turns})} speaker(s).")
            else:
                print("No speech found for speaker labels; continuing without them.")
        except Exception as e:
            print(f"Could not tell the speakers apart ({e}).")
            print("Continuing without speaker labels. Where the language changes, parts")
            print("may be missing: check them against the recording.")
        print()
        print("Step 2 of 2: writing down what is said...")
    print()

    options = dict(
        multilingual=True,  # decide the language for every ~30 s of speech
        hotwords=HINT or None,
        condition_on_previous_text=False,  # avoids repetition loops in long recordings
        beam_size=5,
    )
    if timeline:
        clips = plan_clips(timeline.turns, duration)
        segments, _info = model.transcribe(
            samples, **options, vad_filter=False, word_timestamps=True,
            clip_timestamps=[t for start, end, _who in clips for t in (start, end)],
        )
    else:
        clips = []
        # skips silence; also prevents made-up text in quiet parts
        segments, _info = model.transcribe(samples, **options, vad_filter=True)

    srt_entries = []
    step_started = last_status = time.time()
    with open(partial, "w", encoding="utf-8-sig", newline="\r\n") as out:
        out.write(f"Transcript of: {audio.name}\n")
        out.write(f"Created: {datetime.now():%Y-%m-%d %H:%M}   Model: {label}")
        out.write(f"   Speakers: {num_speakers if num_speakers > 1 else 'auto'}\n\n"
                  if timeline else "\n\n")
        writer = TurnWriter(out, srt_entries)

        clip_idx = 0
        for seg in segments:
            if timeline:
                for start, end, text in ([(w.start, w.end, w.word) for w in seg.words]
                                         or [(seg.start, seg.end, seg.text)]):
                    while clip_idx + 1 < len(clips) and (start + end) / 2 > clips[clip_idx][1]:
                        clip_idx += 1
                    writer.add(start, end, text,
                               timeline.speaker_at(start, end, clips[clip_idx][2]))
            else:
                writer.add(seg.start, seg.end, seg.text, None)

            now = time.time()
            if duration and now - last_status > 30:
                last_status = now
                frac = min(seg.end / duration, 1.0)
                if frac > 0.02:
                    left = (now - step_started) * (1 - frac) / frac
                    print(f"      ... {frac:.0%} done, {time_left_text(left)}")
        writer.flush()
        if not writer.wrote_any:
            out.write("(No speech was found in this recording.)\n")
            print("No speech was found in this recording.")

    if txt_path.exists():
        txt_path.unlink()
    partial.rename(txt_path)

    if WRITE_SRT:
        with open(srt_path, "w", encoding="utf-8", newline="\r\n") as srt:
            for i, (start, end, text) in enumerate(srt_entries, 1):
                srt.write(f"{i}\n{srt_time(start)} --> {srt_time(end)}\n{text}\n\n")

    print(f"Done in {minutes_text(time.time() - started)}. Saved to:")
    print(f"  {txt_path}")
    if timeline:
        print(f"Tip: to replace '{SPEAKER_LABEL} 1' with a name, open the file in Notepad")
        print("and use Edit > Replace (Ctrl+H).")
    return txt_path


def main():
    parser = argparse.ArgumentParser(description="Transcribe Hungarian/Serbian recordings.")
    parser.add_argument("files", nargs="*", help="audio files (a file picker opens if none)")
    parser.add_argument("--model", default="large-v3-turbo", choices=sorted(MODELS))
    parser.add_argument("--speakers", type=int, default=None,
                        help="number of speakers (1 = one, no labels; 0 = guess); asked if omitted")
    parser.add_argument("--download-only", action="store_true", help="just fetch the models")
    parser.add_argument("--no-open", action="store_true", help="don't open the result")
    parser.add_argument("--diarize-to", help=argparse.SUPPRESS)  # internal: speaker step
    args = parser.parse_args()

    if args.diarize_to:
        speakers = DEFAULT_SPEAKERS if args.speakers is None else args.speakers
        run_diarization(Path(args.files[0]), speakers, args.diarize_to)
        return 0

    if args.download_only:
        if not try_load_model(args.model):
            return 1
        try:
            ensure_speaker_models()
        except Exception as e:
            print(f"Could not download the speaker models: {type(e).__name__}: {e}")
            return 1
        print("Models are ready.")
        return 0

    files = [Path(f) for f in args.files] or [Path(f) for f in pick_files()]
    if not files:
        print("No recording was chosen.")
        return 1

    missing = [f for f in files if not f.is_file()]
    for f in missing:
        print(f"Can't find this file: {f}")
    files = [f for f in files if f.is_file()]
    if not files:
        return 1

    num_speakers = args.speakers if args.speakers is not None else ask_num_speakers()

    keep_computer_awake()
    model = try_load_model(args.model)
    if not model:
        return 1
    label = MODELS[args.model][0]

    done, failed = [], []
    for audio in files:
        try:
            done.append(transcribe_file(model, audio, label, num_speakers))
        except KeyboardInterrupt:
            print("\nStopped.")
            break
        except Exception as e:  # keep going with the other files
            print(f"\nSomething went wrong with {audio.name}: {e}")
            failed.append(audio)

    if failed:
        print("\nThese could not be transcribed:")
        for f in failed:
            print(f"  {f}")

    if done and not args.no_open and sys.platform == "win32":
        try:
            os.startfile(done[-1])
        except Exception:
            pass
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
