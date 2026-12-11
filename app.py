import os, uuid, json, subprocess, shutil, re
from pathlib import Path
from fastapi import FastAPI, UploadFile, File, Form, HTTPException
from fastapi.responses import HTMLResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware

BASE = Path(__file__).parent
WORK = BASE / "work"
WORK.mkdir(exist_ok=True)
app = FastAPI(title="AI Clipper V1")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")
app.mount("/outputs", StaticFiles(directory=WORK), name="outputs")

def run(cmd):
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if p.returncode:
        raise RuntimeError(p.stderr[-1800:])
    return p.stdout

def duration(path):
    out = run(["ffprobe","-v","error","-show_entries","format=duration","-of","default=noprint_wrappers=1:nokey=1",str(path)])
    return float(out.strip())

def get_gemini_segments(path, total, api_key, count):
    # Sample a frame every 2 seconds; send contact-sheet-like individual frames to Gemini.
    import requests, base64
    frames_dir = path.parent / "frames"
    frames_dir.mkdir(exist_ok=True)
    sample_times = list(range(0, max(1, int(total)), 2))
    parts = []
    for t in sample_times[:90]:
        jpg = frames_dir / f"f{t}.jpg"
        subprocess.run(["ffmpeg","-y","-ss",str(t),"-i",str(path),"-frames:v","1","-vf","scale=384:-1","-q:v","6",str(jpg)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if jpg.exists():
            parts.append({"inline_data":{"mime_type":"image/jpeg","data":base64.b64encode(jpg.read_bytes()).decode()}})
            parts.append({"text":f"Timestamp: {t} seconds."})
    if not parts:
        raise RuntimeError("Tidak berhasil mengambil frame dari video.")
    prompt = f"""
Kamu adalah editor video Shorts. Analisis frame video animasi/aksi ini secara kronologis.
Pilih maksimal {count} momen paling menarik yang membentuk klip mandiri dan masuk akal.
Prioritaskan aksi jelas, perubahan situasi, ekspresi kuat, konflik, payoff; hindari frame kosong/blur.
Durasi tiap klip 5-18 detik. Jangan mengarang kejadian yang tidak tampak.
Video berdurasi {total:.1f} detik. Balas HANYA JSON:
{{"clips":[{{"start":0,"end":8,"title":"judul singkat","reason":"alasan"}}]}}
Timestamp harus berdasarkan label timestamp yang disertakan. Klip tidak boleh tumpang tindih.
"""
    parts.append({"text":prompt})
    url = "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent"
    r = requests.post(url, headers={"x-goog-api-key":api_key}, json={"contents":[{"parts":parts}],
                   "generationConfig":{"temperature":0.2,"responseMimeType":"application/json"}}, timeout=180)
    if not r.ok:
        raise RuntimeError("Gemini API: " + r.text[:800])
    data = r.json()
    txt = data["candidates"][0]["content"]["parts"][0]["text"]
    obj = json.loads(txt)
    clips = []
    for c in obj.get("clips",[])[:count]:
        s=max(0,float(c["start"])); e=min(total,float(c["end"]))
        if e-s >= 3:
            clips.append({"start":s,"end":e,"title":str(c.get("title","Highlight")),"reason":str(c.get("reason",""))})
    return clips

@app.get("/", response_class=HTMLResponse)
def home():
    return (BASE/"static/index.html").read_text(encoding="utf-8")

@app.post("/api/analyze")
async def analyze(file: UploadFile = File(None), url: str = Form(""), api_key: str = Form(...),
                  clip_count: int = Form(3), aspect: str = Form("9:16")):
    job = uuid.uuid4().hex[:10]
    folder = WORK/job
    folder.mkdir(parents=True)
    source = folder/"source.mp4"
    try:
        if file and file.filename:
            with source.open("wb") as f:
                shutil.copyfileobj(file.file, f)
        elif url.strip():
            # Download only content the user owns or is authorized to use.
            run(["yt-dlp","--no-playlist","-f","bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/b","--merge-output-format","mp4","-o",str(source),url.strip()])
            if not source.exists():
                candidates=list(folder.glob("source.*"))
                if candidates: candidates[0].rename(source)
        else:
            raise HTTPException(400,"Upload video atau masukkan URL.")
        if not source.exists() or source.stat().st_size == 0:
            raise RuntimeError("File video tidak ditemukan atau kosong.")
        total=duration(source)
        clips=get_gemini_segments(source,total,api_key.strip(),max(1,min(5,clip_count)))
        if not clips:
            raise RuntimeError("AI tidak menemukan klip yang valid. Coba video lain.")
        results=[]
        for i,c in enumerate(clips,1):
            out=folder/f"clip_{i}.mp4"
            vf = "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920" if aspect=="9:16" else "scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080"
            run(["ffmpeg","-y","-ss",str(c["start"]),"-i",str(source),"-t",str(c["end"]-c["start"]),
                 "-vf",vf,"-r","30","-c:v","libx264","-preset","veryfast","-crf","23","-c:a","aac","-b:a","128k","-movflags","+faststart",str(out)])
            results.append({**c,"file":f"/outputs/{job}/{out.name}"})
        return {"job":job,"duration":total,"clips":results}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(500,str(e))
