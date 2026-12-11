import os
import re
import json
import uuid
import math
import base64
import shutil
import subprocess
from pathlib import Path

import requests
from flask import Flask, request, jsonify, send_from_directory

BASE = Path(__file__).parent
WORK = BASE / "work"
WORK.mkdir(exist_ok=True)

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024 * 1024

GEMINI_MODEL = "gemini-3.5-flash-lite"


def run(cmd):
    p = subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True
    )
    if p.returncode != 0:
        raise RuntimeError(p.stderr[-1800:])
    return p.stdout


def get_duration(path):
    out = run([
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(path)
    ])
    return float(out.strip())


def analyze_with_gemini(path, total, api_key, count):
    frames_dir = path.parent / "frames"
    frames_dir.mkdir(exist_ok=True)

    interval = max(2, math.ceil(total / 60))
    parts = []

    for t in range(0, max(1, int(total)), interval):
        jpg = frames_dir / f"frame_{t}.jpg"

        subprocess.run(
            [
                "ffmpeg", "-y", "-ss", str(t),
                "-i", str(path),
                "-frames:v", "1",
                "-vf", "scale=384:-1",
                "-q:v", "7",
                str(jpg)
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL
        )

        if jpg.exists() and jpg.stat().st_size > 0:
            encoded = base64.b64encode(jpg.read_bytes()).decode("utf-8")

            parts.append({
                "inline_data": {
                    "mime_type": "image/jpeg",
                    "data": encoded
                }
            })
            parts.append({
                "text": f"Timestamp video: {t} detik."
            })

    if not parts:
        raise RuntimeError("Gagal mengambil gambar dari video.")

    prompt = f"""
Kamu adalah editor profesional video pendek.

Analisis semua frame berdasarkan urutan waktunya.
Pilih maksimal {count} momen terbaik untuk dijadikan klip mandiri.

Prioritaskan:
- Aksi atau kejadian menarik.
- Ekspresi kuat.
- Konflik dan kejutan.
- Momen lucu atau dramatis.
- Awal dan akhir klip yang masuk akal.

Hindari frame kosong, blur, dan momen tanpa nilai menarik.
Jangan mengarang kejadian yang tidak terlihat.

Durasi video: {total:.1f} detik.
Durasi setiap klip: 5 sampai 25 detik.
Jangan membuat klip yang saling tumpang tindih.

Gunakan timestamp yang tersedia.
Balas hanya JSON dengan format:
{{
  "clips": [
    {{
      "start": 10,
      "end": 25,
      "title": "Judul singkat",
      "reason": "Alasan momen ini menarik"
    }}
  ]
}}
"""

    parts.append({"text": prompt})

    url = (
        "https://generativelanguage.googleapis.com/"
        f"v1beta/models/{GEMINI_MODEL}:generateContent"
    )

    response = requests.post(
        url,
        headers={"x-goog-api-key": api_key},
        json={
            "contents": [{"parts": parts}],
            "generationConfig": {
                "temperature": 0.2,
                "responseMimeType": "application/json"
            }
        },
        timeout=240
    )

    if not response.ok:
        raise RuntimeError(
            "Gemini API: " + response.text[:1000]
        )

    data = response.json()

    try:
        result_text = data["candidates"][0]["content"]["parts"][0]["text"]
    except (KeyError, IndexError, TypeError):
        raise RuntimeError("Gemini tidak memberikan hasil analisis yang valid.")

    result_text = re.sub(
        r"^```(?:json)?\s*|\s*```$",
        "",
        result_text.strip()
    )

    result = json.loads(result_text)
    clips = []

    for clip in result.get("clips", [])[:count]:
        start = max(0, float(clip["start"]))
        end = min(total, float(clip["end"]))

        if end - start >= 3 and start < end:
            clips.append({
                "start": start,
                "end": end,
                "title": str(clip.get("title", "Highlight")),
                "reason": str(clip.get("reason", ""))
            })

    return clips


@app.route("/")
def home():
    return send_from_directory(BASE / "static", "index.html")


@app.route("/api/analyze", methods=["POST"])
def analyze():
    job = uuid.uuid4().hex[:10]
    folder = WORK / job
    folder.mkdir(parents=True, exist_ok=True)

    try:
        uploaded = request.files.get("file")
        video_url = request.form.get("url", "").strip()
        api_key = request.form.get("api_key", "").strip()

        try:
            clip_count = int(request.form.get("clip_count", 3))
        except ValueError:
            clip_count = 3

        clip_count = max(1, min(5, clip_count))

        aspect = request.form.get("aspect", "9:16")
        if aspect not in ("9:16", "16:9"):
            aspect = "9:16"

        if not api_key:
            raise ValueError("API key Gemini belum diisi.")

        source = folder / "source.mp4"

        if uploaded and uploaded.filename:
            uploaded.save(source)

        elif video_url:
            template = str(folder / "source.%(ext)s")

            run([
                "yt-dlp",
                "--no-playlist",
                "-f", "bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/b",
                "--merge-output-format", "mp4",
                "-o", template,
                video_url
            ])

            if not source.exists():
                candidates = list(folder.glob("source.*"))
                candidates = [
                    p for p in candidates
                    if p.suffix.lower() in (
                        ".mp4", ".mkv", ".webm", ".mov"
                    )
                ]

                if candidates:
                    candidates[0].rename(source)

        else:
            raise ValueError("Upload video atau masukkan URL terlebih dahulu.")

        if not source.exists() or source.stat().st_size == 0:
            raise RuntimeError("File video tidak ditemukan atau kosong.")

        total = get_duration(source)

        clips = analyze_with_gemini(
            source,
            total,
            api_key,
            clip_count
        )

        if not clips:
            raise RuntimeError("AI tidak menemukan highlight yang valid.")

        results = []

        for i, clip in enumerate(clips, 1):
            output = folder / f"clip_{i}.mp4"

            if aspect == "9:16":
                vf = (
                    "scale=1080:1920:"
                    "force_original_aspect_ratio=increase,"
                    "crop=1080:1920"
                )
            else:
                vf = (
                    "scale=1920:1080:"
                    "force_original_aspect_ratio=increase,"
                    "crop=1920:1080"
                )

            run([
                "ffmpeg", "-y",
                "-ss", str(clip["start"]),
                "-i", str(source),
                "-t", str(clip["end"] - clip["start"]),
                "-vf", vf,
                "-r", "30",
                "-c:v", "libx264",
                "-preset", "veryfast",
                "-crf", "23",
                "-c:a", "aac",
                "-b:a", "128k",
                "-movflags", "+faststart",
                str(output)
            ])

            results.append({
                **clip,
                "file": f"/outputs/{job}/{output.name}"
            })

        return jsonify({
            "job": job,
            "duration": total,
            "clips": results
        })

    except Exception as error:
        return jsonify({"detail": str(error)}), 500


@app.route("/outputs/<job>/<filename>")
def get_output(job, filename):
    folder = WORK / job

    if not folder.exists():
        return jsonify({"detail": "File tidak ditemukan."}), 404

    return send_from_directory(
        folder,
        filename,
        as_attachment=True
    )


if __name__ == "__main__":
    app.run(
        host="127.0.0.1",
        port=8000,
        debug=False,
        threaded=True
    )
