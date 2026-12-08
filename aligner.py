"""Word-level lyric alignment.

Transcribes the uploaded audio with faster-whisper (word timestamps),
then aligns the *known* lyric text (from LRCLIB / the user) onto the
transcribed words. Lyric words that match a transcribed word inherit its
real vocal timing; unmatched lyric words between two matched anchors are
interpolated between those anchors. Returns None when alignment is not
trustworthy (too few matches), so callers can fall back to line timing.

Environment note: faster-whisper 1.2.1 needs PyAV with the
``metadata_errors`` argument to ``av.open`` — in .venv-lyric this is
pinned as ``av==14.2.0`` (av 19 removed that argument and transcription
silently fails without it).
"""
import difflib
import os
import re
import threading

_MODEL = None
_MODEL_LOCK = threading.Lock()

MIN_MATCH_RATIO = 0.35


def _norm(word: str) -> str:
    return re.sub(r"[^a-z0-9']", "", word.lower()).strip("'")


def _get_model():
    global _MODEL
    if _MODEL is None:
        with _MODEL_LOCK:
            if _MODEL is None:
                from faster_whisper import WhisperModel

                name = os.environ.get("LF_WHISPER_MODEL", "tiny")
                _MODEL = WhisperModel(name, device="cpu", compute_type="int8")
    return _MODEL


def transcribe_words(audio_path):
    """Return [{w, t, end}] from faster-whisper, or [] on any failure."""
    model = _get_model()
    segments, _info = model.transcribe(
        str(audio_path),
        word_timestamps=True,
        vad_filter=True,
        beam_size=1,
    )
    words = []
    for seg in segments:
        for w in (seg.words or []):
            token = (w.word or "").strip()
            if token:
                words.append({"w": token, "t": float(w.start), "end": float(w.end)})
    return words


def align_words(lyric_lines, transcript_words):
    """Pure alignment step (testable without whisper).

    lyric_lines: [{t, text}]  transcript_words: [{w, t, end}]
    Returns new lines with a 'words' list, or None if match ratio is low.
    """
    # Flatten lyric tokens, remembering which line each belongs to.
    tokens = []  # (line_idx, original_token, normalized)
    for li, line in enumerate(lyric_lines):
        for tok in line["text"].split():
            tokens.append((li, tok, _norm(tok)))
    heard = [(_norm(w["w"]), w) for w in transcript_words]
    heard = [(n, w) for n, w in heard if n]
    if not tokens or not heard:
        return None

    lyric_norm = [n for _, _, n in tokens]
    heard_norm = [n for n, _ in heard]
    matcher = difflib.SequenceMatcher(a=lyric_norm, b=heard_norm, autojunk=False)

    assigned = {}  # token_idx -> (t, end)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                w = heard[j1 + k][1]
                assigned[i1 + k] = (w["t"], w["end"])

    if len(assigned) / len(tokens) < MIN_MATCH_RATIO:
        return None

    # Interpolate unassigned tokens between matched anchors.
    idxs = sorted(assigned)
    times = [None] * len(tokens)
    for pos, ti in enumerate(idxs):
        times[ti] = assigned[ti]
    for ti in range(len(tokens)):
        if times[ti] is not None:
            continue
        prev = max((a for a in idxs if a < ti), default=None)
        nxt = min((a for a in idxs if a > ti), default=None)
        line_t = lyric_lines[tokens[ti][0]]["t"]
        if prev is not None and nxt is not None:
            span = nxt - prev
            frac = (ti - prev) / span if span else 0.5
            start = assigned[prev][1] + (assigned[nxt][0] - assigned[prev][1]) * frac
            end = start + max(0.12, (assigned[nxt][0] - assigned[prev][1]) / span * 0.8) if span else start + 0.25
        elif prev is not None:
            start = assigned[prev][1] + 0.28 * (ti - prev)
            end = start + 0.25
        elif nxt is not None:
            end = assigned[nxt][0] - 0.28 * (nxt - ti)
            start = max(line_t, end - 0.25)
        else:
            start, end = line_t, line_t + 0.25
        times[ti] = (round(start, 2), round(max(end, start + 0.08), 2))

    # Enforce monotonic, non-overlapping word times.
    out_tokens = []
    last_end = 0.0
    for ti, (li, tok, _n) in enumerate(tokens):
        start, end = times[ti]
        start = max(float(start), last_end)
        end = max(float(end), start + 0.08)
        last_end = end
        out_tokens.append((li, {"w": tok, "t": round(start, 2), "end": round(end, 2)}))

    lines = []
    for li, line in enumerate(lyric_lines):
        words = [w for owner, w in out_tokens if owner == li]
        if not words:
            continue
        lines.append({**line, "t": words[0]["t"], "words": words})
    return lines or None


def align_lines_to_audio(lyric_lines, audio_path):
    """Transcribe + align. Returns aligned lines or None (fall back)."""
    try:
        heard = transcribe_words(audio_path)
    except Exception:
        return None
    if not heard:
        return None
    try:
        return align_words(lyric_lines, heard)
    except Exception:
        return None
