"""Deterministic render: HTML stage -> JPEG frames -> H.264 MP4.

The stage is a pure function of t (see static/stage.js usage in templates/stage.html),
so every frame is reproducible and the preview is pixel-identical to the export.
"""
import asyncio
import json
import os
import shutil
import subprocess
import time
import uuid
from pathlib import Path

from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parent
WORK = ROOT / "work"
WORK.mkdir(exist_ok=True)

W, H = 720, 1280
SCALE = 1.5           # -> 1080x1920 output
FPS = 30
CHROME = os.environ.get("LF_CHROME", "/usr/bin/google-chrome")

THEMES = {"editor", "comment", "lock", "player", "notes", "sub"}


def build_project(spec: dict) -> dict:
    lines = []
    for ln in spec.get("lines", []):
        txt = (ln.get("text") or "").strip()[:220]
        if not txt:
            continue
        try:
            t = float(ln.get("t"))
        except (TypeError, ValueError):
            continue
        entry = {"t": max(0.0, round(t, 2)), "text": txt}
        words = []
        for wd in ln.get("words") or []:
            wtxt = (wd.get("w") or "").strip()[:60]
            if not wtxt:
                continue
            try:
                wt, wend = float(wd.get("t")), float(wd.get("end"))
            except (TypeError, ValueError):
                continue
            words.append({"w": wtxt, "t": max(0.0, round(wt, 2)),
                          "end": max(round(wt, 2) + 0.05, round(wend, 2))})
        words.sort(key=lambda x: x["t"])
        if words:
            entry["words"] = words
        lines.append(entry)
    lines.sort(key=lambda x: x["t"])
    if not lines:
        raise ValueError("minimal satu baris lirik dengan waktu")

    dur = spec.get("duration")
    try:
        dur = float(dur) if dur not in (None, "", 0) else None
    except (TypeError, ValueError):
        dur = None
    if not dur:
        dur = lines[-1]["t"] + 4
    dur = min(max(dur, lines[-1]["t"] + 1.5), 300)

    theme = spec.get("theme") if spec.get("theme") in THEMES else "editor"
    return {
        "lines": lines,
        "duration": round(dur, 2),
        "theme": theme,
        "song": (spec.get("song") or "untitled")[:60],
        "artist": (spec.get("artist") or "")[:60],
        "accent": spec.get("accent") or "#ff5c39",
        "accent2": spec.get("accent2") or "#8fb8ff",
        "comment": (spec.get("comment") or "")[:90],
        "caption": (spec.get("caption") or "")[:90],
        "date": (spec.get("date") or "")[:40],
        "clock": (spec.get("clock") or "")[:10],
        "kicker": (spec.get("kicker") or "")[:40],
        "subline": (spec.get("subline") or "")[:80],
        "notifLabel": (spec.get("notifLabel") or "")[:40],
        "bg": spec.get("bg") or "",
        "hud": bool(spec.get("hud", True)),
        "grain": bool(spec.get("grain", True)),
        "vignette": bool(spec.get("vignette", True)),
        "motion": bool(spec.get("motion", True)),
        "flash": bool(spec.get("flash", True)),
    }


async def _frames(project: dict, job: Path, url: str, on_progress=None) -> int:
    out = job / "frames"
    out.mkdir(parents=True, exist_ok=True)
    total = int(round(project["duration"] * FPS))
    started = time.time()
    browser = None
    try:
        async with async_playwright() as pw:
            try:
                browser = await pw.chromium.launch(
                    executable_path=CHROME,
                    channel="chrome",
                    args=["--force-color-profile=srgb", "--hide-scrollbars",
                          "--disable-lcd-text", "--font-render-hinting=none",
                          "--disable-dev-shm-usage", "--no-sandbox"],
                )
            except Exception:
                browser = await pw.chromium.launch(
                    executable_path=CHROME,
                    args=["--force-color-profile=srgb", "--hide-scrollbars",
                          "--disable-lcd-text", "--font-render-hinting=none",
                          "--disable-dev-shm-usage", "--no-sandbox"],
                )
            page = await browser.new_page(viewport={"width": W, "height": H},
                                          device_scale_factor=SCALE)
            page.on("console", lambda m: print("stage:", m.type, m.text, flush=True))
            page.on("pageerror", lambda e: print("stage-err:", e, flush=True))
            await page.goto(url, wait_until="load")
            await page.wait_for_function("window.__ready === true", timeout=60000)
            for n in range(total):
                await page.evaluate("t => window.renderAt(t)", n / FPS)
                await page.screenshot(path=str(out / f"{n:05d}.jpg"), type="jpeg",
                                      quality=94, clip={"x": 0, "y": 0, "width": W, "height": H})
                if on_progress and n % 10 == 0:
                    on_progress(0.9 * n / total)
        return total
    finally:
        if browser:
            await browser.close()


def _encode(job: Path, audio, out: Path, duration: float):
    cmd = ["ffmpeg", "-y", "-loglevel", "error",
           "-framerate", str(FPS), "-i", str(job / "frames" / "%05d.jpg")]
    if audio:
        cmd += ["-i", str(audio)]
    cmd += ["-c:v", "libx264", "-preset", "medium", "-crf", "19",
            "-profile:v", "high", "-pix_fmt", "yuv420p", "-r", str(FPS),
            "-t", f"{duration:.2f}", "-movflags", "+faststart"]
    if audio:
        cmd += ["-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-shortest"]
    cmd += [str(out)]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def render(spec: dict, audio, base_url: str, on_progress=None) -> Path:
    project = build_project(spec)
    job = WORK / uuid.uuid4().hex[:12]
    job.mkdir(parents=True, exist_ok=True)
    (job / "project.json").write_text(json.dumps(project))
    t0 = time.time()
    try:
        total = asyncio.run(_frames(project, job, f"{base_url}/renderstage/{job.name}", on_progress))
        if on_progress:
            on_progress(0.93)
        _encode(job, audio, job / "out.mp4", project["duration"])
        (job / "meta.json").write_text(json.dumps({
            "frames": total, "render_s": round(time.time() - t0, 1),
            "bytes": (job / "out.mp4").stat().st_size}))
        return job
    finally:
        shutil.rmtree(job / "frames", ignore_errors=True)
