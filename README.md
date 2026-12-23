# ClipMaster AI — MVP starter

A mobile-friendly web app starter for creating short clips from videos you own or are authorized to edit.

## Important YouTube limitation
A YouTube URL alone is not a downloadable video source. This MVP accepts a YouTube URL as a reference, but requires you to upload the original video file (or another authorized video file) for processing. It does not bypass YouTube restrictions or download protected videos.

## What this first version does
- Mobile-friendly browser interface
- Accepts a YouTube URL as a reference
- Accepts an uploaded MP4/MOV video
- Transcribes speech with Faster-Whisper (Hindi/English/multilingual)
- Creates candidate short clips from transcript segments
- Burns readable subtitles into vertical 9:16 MP4 clips
- Returns generated clips for download

## Requirements
- Python 3.10+
- FFmpeg installed and available on PATH
- For CPU use, allow time for transcription. A GPU is optional.

## Run locally
1. Install FFmpeg.
2. Open a terminal in `backend/`.
3. Create a virtual environment and install dependencies:
   ```bash
   python -m venv .venv
   # Windows: .venv\\Scripts\\activate
   # macOS/Linux: source .venv/bin/activate
   pip install -r requirements.txt
   ```
4. Start the API:
   ```bash
   uvicorn app:app --host 0.0.0.0 --port 8000
   ```
5. Open `frontend/index.html` in a browser, or serve the frontend:
   ```bash
   python -m http.server 5500 --directory ../frontend
   ```
6. Visit `http://localhost:5500`. Set API URL to `http://localhost:8000` if needed.

## Notes
- This is a starter MVP, not a hosted production service.
- The first version uses a simple transcript-based highlight heuristic. A later version can add an LLM-based highlight ranker, face-aware reframing, user accounts, job queues, cloud storage and payments.
- Do not upload content unless you own it or have permission to process and edit it.
- Set `MAX_UPLOAD_MB` in the environment to change the upload size limit (default 800 MB).
