import os, re, uuid, shutil, subprocess
from pathlib import Path
from typing import Optional
from fastapi import FastAPI, UploadFile, File, Form, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from faster_whisper import WhisperModel

BASE = Path(__file__).resolve().parent
WORK = BASE / "work"
OUTPUT = BASE / "outputs"
WORK.mkdir(exist_ok=True)
OUTPUT.mkdir(exist_ok=True)

MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "800"))
MODEL_SIZE = os.getenv("WHISPER_MODEL", "small")
_model = None

app = FastAPI(title="ClipMaster AI API", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Restrict to your deployed frontend domain in production.
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.mount("/outputs", StaticFiles(directory=str(OUTPUT)), name="outputs")

def get_model():
    global _model
    if _model is None:
        # int8 keeps CPU memory use more manageable.
        _model = WhisperModel(MODEL_SIZE, device="cpu", compute_type="int8")
    return _model

def run(cmd):
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if p.returncode:
        raise RuntimeError(p.stderr[-2500:])
    return p.stdout

def safe_name(name: str) -> str:
    suffix = Path(name or "video.mp4").suffix.lower()
    if suffix not in {".mp4", ".mov", ".m4v", ".webm", ".mkv"}:
        suffix = ".mp4"
    return f"{uuid.uuid4().hex}{suffix}"

def ass_time(seconds: float) -> str:
    cs = max(0, int(round(seconds * 100)))
    h, rem = divmod(cs, 360000)
    m, rem = divmod(rem, 6000)
    s, c = divmod(rem, 100)
    return f"{h}:{m:02d}:{s:02d}.{c:02d}"

def esc_ass(s: str) -> str:
    return s.replace("\\", r"\\").replace("{", r"\{").replace("}", r"\}").replace("\n", " ")

def make_ass(segments, start, end, path):
    # ASS subtitle canvas is portrait 1080x1920; subtitles sit in lower safe area.
    header = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,Arial,58,&H00FFFFFF,&H0000FFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,4,1,2,70,70,260,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = [header]
    for seg in segments:
        a, b = max(start, seg["start"]), min(end, seg["end"])
        if b <= a:
            continue
        txt = esc_ass(seg["text"])
        lines.append(f"Dialogue: 0,{ass_time(a-start)},{ass_time(b-start)},Default,,0,0,0,,{txt}\n")
    Path(path).write_text("".join(lines), encoding="utf-8")

def choose_clips(segments, duration, clip_len=35, max_clips=5):
    # Baseline heuristic: rank transcript windows by speech density and useful phrase cues.
    if duration <= 0:
        return []
    windows = []
    step = max(10, clip_len // 2)
    cues = ("because", "secret", "important", "remember", "लेकिन", "क्योंकि", "सबसे", "कैसे", "क्यों", "ध्यान")
    for start in range(0, max(1, int(duration - 5)), step):
        end = min(duration, start + clip_len)
        words, text = 0, []
        for s in segments:
            if s["end"] > start and s["start"] < end:
                text.append(s["text"])
                words += len(s["text"].split())
        if words < 12:
            continue
        joined = " ".join(text).lower()
        cue_score = sum(joined.count(c) for c in cues)
        density = words / max(1, end - start)
        score = density + cue_score * 0.7
        windows.append({"start": float(start), "end": float(end), "score": score, "text": joined})
    windows.sort(key=lambda x: x["score"], reverse=True)
    picked = []
    for w in windows:
        if all(abs(w["start"] - p["start"]) >= clip_len * 0.7 for p in picked):
            picked.append(w)
        if len(picked) >= max_clips:
            break
    return sorted(picked, key=lambda x: x["start"])

@app.get("/health")
def health():
    return {"ok": True, "service": "ClipMaster AI"}

@app.post("/api/process")
async def process_video(
    video: UploadFile = File(...),
    youtube_url: Optional[str] = Form(None),
    subtitle_language: str = Form("both"),
    max_clips: int = Form(5),
    clip_length: int = Form(35),
):
    allowed = {".mp4", ".mov", ".m4v", ".webm", ".mkv"}
    suffix = Path(video.filename or "").suffix.lower()
    if suffix not in allowed:
        raise HTTPException(400, "Please upload an MP4, MOV, M4V, WEBM or MKV video.")
    job = uuid.uuid4().hex
    input_path = WORK / safe_name(video.filename)
    size = 0
    try:
        with input_path.open("wb") as f:
            while True:
                chunk = await video.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_UPLOAD_MB * 1024 * 1024:
                    raise HTTPException(413, f"Upload exceeds {MAX_UPLOAD_MB} MB limit.")
                f.write(chunk)

        probe = run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                     "-of", "default=noprint_wrappers=1:nokey=1", str(input_path)])
        duration = float(probe.strip())
        if duration < 8:
            raise HTTPException(400, "Video is too short. Please upload at least 8 seconds.")

        model = get_model()
        lang = None if subtitle_language == "both" else subtitle_language
        segments_iter, info = model.transcribe(str(input_path), language=lang, vad_filter=True)
        segments = [{"start": float(s.start), "end": float(s.end), "text": s.text.strip()}
                    for s in segments_iter if s.text.strip()]
        if not segments:
            raise HTTPException(422, "No speech was detected. Try a clearer video with spoken audio.")

        clips = choose_clips(segments, duration, max(15, min(clip_length, 60)),
                             max(1, min(max_clips, 10)))
        if not clips:
            clips = [{"start": 0.0, "end": min(duration, 35.0), "score": 0, "text": ""}]

        results = []
        for idx, clip in enumerate(clips, 1):
            clip_id = f"{job}_clip_{idx}.mp4"
            out = OUTPUT / clip_id
            ass = WORK / f"{job}_{idx}.ass"
            make_ass(segments, clip["start"], clip["end"], ass)
            # Center-crop to 9:16, scale to 1080x1920, burn subtitles.
            vf = "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1,subtitles=" + str(ass).replace("\\", "/").replace(":", r"\:")
            run(["ffmpeg", "-y", "-ss", str(clip["start"]), "-i", str(input_path),
                 "-t", str(clip["end"] - clip["start"]), "-vf", vf,
                 "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
                 "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(out)])
            results.append({
                "name": f"Clip {idx}",
                "start": round(clip["start"], 1),
                "end": round(clip["end"], 1),
                "download_url": f"/outputs/{clip_id}"
            })
            ass.unlink(missing_ok=True)

        return {"job_id": job, "detected_language": info.language,
                "duration_seconds": round(duration, 1), "clips": results,
                "youtube_url_reference": youtube_url or None}
    except HTTPException:
        raise
    except FileNotFoundError as e:
        raise HTTPException(500, "FFmpeg/FFprobe was not found. Install FFmpeg and add it to PATH.") from e
    except Exception as e:
        raise HTTPException(500, f"Processing failed: {str(e)[:800]}") from e
    finally:
        input_path.unlink(missing_ok=True)
