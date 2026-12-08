import json
import os
import queue
import re
import subprocess
import tempfile
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from flask import (Flask, abort, jsonify, render_template, request,
                   send_file, send_from_directory)
from werkzeug.utils import secure_filename

import renderer as R
from aligner import align_lines_to_audio

ROOT = Path(__file__).resolve().parent
WORK = ROOT / "work"
UP = ROOT / "uploads"
PREV = ROOT / "preview"
for d in (WORK, UP, PREV):
    d.mkdir(exist_ok=True)

app = Flask(__name__)
app.jinja_env.auto_reload = True
app.config["TEMPLATES_AUTO_RELOAD"] = True
app.config["MAX_CONTENT_LENGTH"] = 150 * 1024 * 1024

JOBS: dict[str, dict] = {}
QUEUE: "queue.Queue[str]" = queue.Queue()

THEMES = {
    "editor": "Editor kode",
    "comment": "Rekaman + stiker komentar",
    "lock": "Lock screen notifikasi",
    "player": "Kartu player + serif",
    "notes": "Catatan tempel",
    "sub": "Subtitle sinematik",
}


# ------------------------------------------------------------------ parsing
def parse_lyrics(raw: str):
    out = []
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        m = re.match(r"^\[?(\d{1,2}):(\d{1,2})(?:[.,](\d{1,2}))?\]?\s*(.*)$", line)
        if m:
            fraction = m[3] or ""
            t = int(m[1]) * 60 + int(m[2]) + (int(fraction) / (10 ** len(fraction)) if fraction else 0)
            txt = m[4]
        else:
            m = re.match(r"^(\d{1,3}(?:[.,]\d{1,2})?)\s*[|>-]\s*(.+)$", line)
            if not m:
                continue
            t = float(m[1].replace(",", "."))
            txt = m[2]
        txt = txt.strip()
        if txt:
            out.append({"t": round(t, 2), "text": txt})
    out.sort(key=lambda x: x["t"])
    return out


def form_spec(form, bg_url=""):
    lines = []
    if form.get("lines_json"):
        try:
            lines = json.loads(form["lines_json"])
        except json.JSONDecodeError:
            lines = []
    if not lines and form.get("lyrics"):
        lines = parse_lyrics(form["lyrics"])
    return {
        "lines": lines,
        "duration": form.get("duration"),
        "theme": form.get("theme") or "editor",
        "song": form.get("song") or "",
        "artist": form.get("artist") or "",
        "accent": form.get("accent") or "#ff5c39",
        "accent2": form.get("accent2") or "#8fb8ff",
        "comment": form.get("comment") or "",
        "caption": form.get("caption") or "",
        "date": form.get("date") or "",
        "clock": form.get("clock") or "",
        "kicker": form.get("kicker") or "",
        "subline": form.get("subline") or "",
        "notifLabel": form.get("notifLabel") or "",
        "bg": bg_url,
        "hud": form.get("hud", "1") == "1",
        "grain": form.get("grain", "1") == "1",
        "vignette": form.get("vignette", "1") == "1",
        "motion": form.get("motion", "1") == "1",
        "flash": form.get("flash", "1") == "1",
    }


IMG = {".png", ".jpg", ".jpeg", ".webp"}
AUD = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"}


def save_upload(fs, allowed):
    if not fs or not fs.filename:
        return None
    ext = Path(secure_filename(fs.filename)).suffix.lower()
    if ext not in allowed:
        return None
    name = uuid.uuid4().hex[:12] + ext
    fs.save(UP / name)
    return name


def fetch_lrclib(song, artist):
    query = urlencode({"track_name": song, "artist_name": artist})
    req = Request(
        f"https://lrclib.net/api/search?{query}",
        headers={"User-Agent": "LyricFit/1.1 (lyric video studio)"},
    )
    with urlopen(req, timeout=15) as response:
        return json.loads(response.read().decode("utf-8"))


def save_temp_audio(file_storage):
    """Save an uploaded audio file to a temp path (caller unlinks it)."""
    if not file_storage or not file_storage.filename:
        return None
    suffix = Path(secure_filename(file_storage.filename)).suffix.lower()
    if suffix not in AUD:
        return None
    fd, name = tempfile.mkstemp(suffix=suffix)
    os.close(fd)
    file_storage.save(name)
    return Path(name)


def probe_audio_tags(path):
    if not path:
        return {}
    try:
        result = subprocess.run(
            ["ffprobe", "-v", "quiet", "-show_entries",
             "format=duration:format_tags=title,artist", "-of", "json", str(path)],
            capture_output=True, text=True, timeout=10, check=True,
        )
        fmt = json.loads(result.stdout).get("format", {})
        tags = {str(k).lower(): str(v) for k, v in fmt.get("tags", {}).items()}
        try:
            tags["duration"] = float(fmt["duration"])
        except (KeyError, TypeError, ValueError):
            pass
        return tags
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
        return {}


def uploaded_audio_tags(file_storage):
    path = save_temp_audio(file_storage)
    if not path:
        return {}
    try:
        return probe_audio_tags(path)
    finally:
        path.unlink(missing_ok=True)


def parse_synced_lyrics(raw):
    return parse_lyrics(raw or "")


def sync_lines_to_duration(lines, source_duration, audio_duration):
    try:
        source = float(source_duration)
        target = float(audio_duration)
    except (TypeError, ValueError):
        return lines, 1.0
    if source <= 0 or target <= 0:
        return lines, 1.0
    ratio = target / source
    if not 0.6 <= ratio <= 1.4:
        return lines, 1.0
    return [{**line, "t": round(line["t"] * ratio, 2)} for line in lines], ratio


# ------------------------------------------------------------------ views
@app.route("/")
def index():
    return render_template("studio.html", themes=THEMES)


@app.route("/static/fonts/<path:name>")
def font_file(name):
    return send_from_directory(ROOT / "static" / "fonts", name, max_age=86400)


@app.route("/stage/<pid>")
@app.route("/renderstage/<pid>")
def stage(pid):
    f = PREV / f"{pid}.json"
    if not f.exists():
        f = WORK / pid / "project.json"
    if not f.exists():
        abort(404)
    project = json.loads(f.read_text())
    if project.get("bg"):
        project["bg"] = f"/uploads/{project['bg']}"
    return render_template("stage.html", project=project)


@app.route("/uploads/<name>")
def uploads(name):
    return send_from_directory(UP, name, max_age=3600)


@app.post("/api/preview")
def api_preview():
    bg = save_upload(request.files.get("bg"), IMG)
    try:
        project = R.build_project(form_spec(request.form, bg or ""))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    pid = uuid.uuid4().hex[:12]
    (PREV / f"{pid}.json").write_text(json.dumps(project))
    for old in sorted(PREV.glob("*.json"), key=lambda p: p.stat().st_mtime)[:-60]:
        old.unlink(missing_ok=True)
    return jsonify({"id": pid, "duration": project["duration"], "lines": len(project["lines"])})


@app.post("/api/lyrics")
def api_lyrics():
    audio_path = save_temp_audio(request.files.get("audio"))
    try:
        return _api_lyrics(audio_path)
    finally:
        if audio_path:
            audio_path.unlink(missing_ok=True)


def _api_lyrics(audio_path):
    tags = probe_audio_tags(audio_path)
    song = (tags.get("title") or request.form.get("song") or "").strip()
    artist = (tags.get("artist") or request.form.get("artist") or "").strip()
    if not song:
        return jsonify({"error": "Tag audio tidak berisi judul lagu. Isi judul/artis di atas agar lirik dicari untuk lagu yang benar."}), 400
    try:
        matches = fetch_lrclib(song, artist)
    except Exception:
        return jsonify({"error": "Pencarian lirik sedang gagal. Coba lagi sebentar."}), 502
    candidates = [m for m in matches if m.get("syncedLyrics")]
    if not candidates:
        return jsonify({"error": "Lirik bertiming tidak ditemukan untuk lagu ini."}), 404
    # Prefer title/artist exact matches over broad search results.
    match = next((m for m in candidates
                  if m.get("trackName", "").casefold() == song.casefold()
                  and (not artist or m.get("artistName", "").casefold() == artist.casefold())),
                 candidates[0])
    lines = parse_synced_lyrics(match["syncedLyrics"])
    if not lines:
        return jsonify({"error": "Lirik ditemukan, tetapi format timing-nya tidak terbaca."}), 422
    source_duration = match.get("duration")
    audio_duration = tags.get("duration") or request.form.get("audio_duration")
    lines, sync_ratio = sync_lines_to_duration(lines, source_duration, audio_duration)
    # Word-level alignment against the actual vocal in the uploaded audio.
    # On success each line gains 'words' with real per-word timestamps and
    # the line start moves to its first sung word. On any failure we keep
    # the line-level timing above (aligned=False).
    aligned = False
    if audio_path:
        word_lines = align_lines_to_audio(lines, audio_path)
        if word_lines:
            lines, aligned = word_lines, True
    return jsonify({"lines": lines, "song": match.get("trackName", song),
                    "artist": match.get("artistName", artist), "source": "LRCLIB",
                    "duration": source_duration, "sync_ratio": sync_ratio,
                    "aligned": aligned})


@app.post("/api/render")
def api_render():
    bg = save_upload(request.files.get("bg"), IMG)
    audio = save_upload(request.files.get("audio"), AUD)
    try:
        project = R.build_project(form_spec(request.form, bg or ""))
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    jid = uuid.uuid4().hex[:12]
    JOBS[jid] = {"state": "queued", "progress": 0.0, "error": None,
                 "dir": None, "audio": audio, "project": project}
    QUEUE.put(jid)
    return jsonify({"job": jid})


@app.get("/api/job/<jid>")
def api_job(jid):
    j = JOBS.get(jid)
    if not j:
        abort(404)
    return jsonify({"state": j["state"], "progress": j["progress"], "error": j["error"]})


@app.get("/api/file/<jid>")
def api_file(jid):
    j = JOBS.get(jid)
    if not j or j["state"] != "done":
        abort(409)
    song = re.sub(r"[^a-z0-9]+", "-", j["project"]["song"].lower()).strip("-") or "lyric"
    return send_file(Path(j["dir"]) / "out.mp4", mimetype="video/mp4",
                     as_attachment=True, download_name=f"{song}-{jid[:4]}.mp4")


# ------------------------------------------------------------------ worker
def worker():
    base = os.environ.get("LF_BASE", "http://127.0.0.1:8099")
    while True:
        jid = QUEUE.get()
        j = JOBS.get(jid)
        if not j:
            continue
        j["state"] = "rendering"

        def prog(p, j=j):
            j["progress"] = round(min(0.99, p), 3)

        try:
            jobdir = R.render(j["project"], UP / j["audio"] if j["audio"] else None, base, prog)
            j["dir"], j["progress"], j["state"] = str(jobdir), 1.0, "done"
        except Exception as e:
            j["state"] = "error"
            j["error"] = f"{type(e).__name__}: {e}"[:280]
        finally:
            if j["audio"]:
                (UP / j["audio"]).unlink(missing_ok=True)


threading.Thread(target=worker, daemon=True).start()

if __name__ == "__main__":
    app.run("127.0.0.1", int(os.environ.get("PORT", "8099")), threaded=True, debug=False)
