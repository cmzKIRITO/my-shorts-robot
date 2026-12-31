"""
Automated YouTube Shorts Generator
Pipeline: Topic -> Gemini Script -> Edge-TTS Voice + Subtitles -> Pexels Clips -> FFmpeg 9:16 Video -> YouTube Upload (optional)
"""
import asyncio
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import edge_tts
import requests
from dotenv import load_dotenv
from google import genai
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

load_dotenv()

ROOT = Path(__file__).parent
TOPICS_FILE = ROOT / "topics.txt"
USED_FILE = ROOT / "used_topics.txt"
WORK_DIR = ROOT / "work"
OUTPUT_DIR = ROOT / "output"
FINAL_VIDEO = OUTPUT_DIR / "short.mp4"

VOICE = os.getenv("EDGE_TTS_VOICE", "en-US-AndrewNeural")
PRIVACY_STATUS = os.getenv("YOUTUBE_PRIVACY", "private")


def pick_next_topic() -> str:
    topics = [line.strip() for line in TOPICS_FILE.read_text(encoding="utf-8").splitlines() if line.strip()]
    used = set()
    if USED_FILE.exists():
        used = {line.strip() for line in USED_FILE.read_text(encoding="utf-8").splitlines() if line.strip()}
    for topic in topics:
        if topic not in used:
            return topic
    raise RuntimeError("No unused topics left in topics.txt! Add more lines to topics.txt.")


def mark_topic_used(topic: str) -> None:
    with USED_FILE.open("a", encoding="utf-8") as f:
        f.write(topic + "\n")


def generate_script(topic: str) -> dict:
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("Missing GEMINI_API_KEY environment variable.")

    client = genai.Client(api_key=api_key)
    prompt = f"""
Create a punchy 25-to-35-second YouTube Short script explaining: "{topic}"

Return ONLY valid JSON with these exact keys:
{{
  "title": "Short catchy title under 65 characters",
  "description": "2-sentence description with 3 relevant hashtags",
  "script": "Spoken narration only (70-95 words). Start with a 1-sentence hook. No emojis, no stage directions, no markdown.",
  "keywords": ["simple visual search term 1", "simple visual search term 2", "simple visual search term 3"]
}}
"""
    response = client.models.generate_content(
        model="gemini-2.5-flash",
        contents=prompt,
    )
    raw = response.text.strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.MULTILINE).strip()
    data = json.loads(raw)
    if not all(k in data for k in ("title", "description", "script", "keywords")):
        raise ValueError(f"Unexpected JSON format from Gemini: {data}")
    return data


async def create_voiceover_and_srt(text: str, audio_path: Path, srt_path: Path) -> None:
    communicate = edge_tts.Communicate(text, VOICE)
    submaker = edge_tts.SubMaker()
    with audio_path.open("wb") as audio_file:
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                audio_file.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                submaker.feed(chunk)
    srt_path.write_text(submaker.get_srt(), encoding="utf-8")


def get_audio_duration(audio_path: Path) -> float:
    result = subprocess.run(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(audio_path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return float(result.stdout.strip())


def download_pexels_clips(keywords: list[str], dest_dir: Path) -> list[Path]:
    api_key = os.environ.get("PEXELS_API_KEY")
    if not api_key:
        raise RuntimeError("Missing PEXELS_API_KEY environment variable.")

    headers = {"Authorization": api_key}
    downloaded: list[Path] = []
    seen_ids = set()

    for kw in keywords:
        resp = requests.get(
            "https://api.pexels.com/videos/search",
            headers=headers,
            params={"query": kw, "orientation": "portrait", "per_page": 5, "size": "medium"},
            timeout=30,
        )
        resp.raise_for_status()
        videos = resp.json().get("videos", [])
        for v in videos:
            vid = v.get("id")
            if vid in seen_ids:
                continue
            files = sorted(
                [f for f in v.get("video_files", []) if f.get("file_type") == "video/mp4" and f.get("height", 0) >= 720],
                key=lambda x: x.get("height", 0),
            )
            if not files:
                continue
            url = files[0]["link"]
            out = dest_dir / f"clip_{len(downloaded)}.mp4"
            with requests.get(url, stream=True, timeout=60) as r:
                r.raise_for_status()
                with out.open("wb") as f:
                    for chunk in r.iter_content(chunk_size=1024 * 256):
                        f.write(chunk)
            seen_ids.add(vid)
            downloaded.append(out)
            break

    if not downloaded:
        raise RuntimeError("Could not find any matching portrait videos on Pexels.")
    return downloaded


def build_video(clips: list[Path], audio_path: Path, srt_path: Path, output_path: Path) -> None:
    duration = get_audio_duration(audio_path)
    per_clip = duration / len(clips)

    normalized: list[Path] = []
    for idx, clip in enumerate(clips):
        norm = WORK_DIR / f"norm_{idx}.mp4"
        subprocess.run(
            [
                "ffmpeg", "-y", "-stream_loop", "-1", "-i", str(clip),
                "-t", f"{per_clip:.2f}",
                "-vf", "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1,fps=30",
                "-an", "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
                str(norm),
            ],
            check=True,
        )
        normalized.append(norm)

    concat_list = WORK_DIR / "concat.txt"
    concat_list.write_text("\n".join(f"file '{p.resolve()}'" for p in normalized), encoding="utf-8")

    # Escape path for FFmpeg subtitles filter
    srt_escaped = str(srt_path.resolve()).replace("\\", "/").replace(":", "\\:")
    style = "FontName=DejaVu Sans,FontSize=18,Bold=1,PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,Outline=2,Alignment=2,MarginV=180"

    subprocess.run(
        [
            "ffmpeg", "-y",
            "-f", "concat", "-safe", "0", "-i", str(concat_list),
            "-i", str(audio_path),
            "-vf", f"subtitles='{srt_escaped}':force_style='{style}'",
            "-c:v", "libx264", "-preset", "medium", "-crf", "21",
            "-c:a", "aac", "-b:a", "192k",
            "-shortest", "-movflags", "+faststart",
            str(output_path),
        ],
        check=True,
    )


def upload_to_youtube(video_path: Path, title: str, description: str) -> None:
    client_id = os.getenv("YOUTUBE_CLIENT_ID")
    client_secret = os.getenv("YOUTUBE_CLIENT_SECRET")
    refresh_token = os.getenv("YOUTUBE_REFRESH_TOKEN")

    if not all([client_id, client_secret, refresh_token]):
        print("YouTube credentials not set — skipping upload (test mode).")
        print(f"Video saved at: {video_path}")
        return

    creds = Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=client_id,
        client_secret=client_secret,
        scopes=["https://www.googleapis.com/auth/youtube.upload"],
    )
    youtube = build("youtube", "v3", credentials=creds)

    body = {
        "snippet": {
            "title": title[:100],
            "description": description,
            "categoryId": "27",  # Education
        },
        "status": {
            "privacyStatus": PRIVACY_STATUS,
            "selfDeclaredMadeForKids": False,
        },
    }
    media = MediaFileUpload(str(video_path), chunksize=-1, resumable=True, mimetype="video/mp4")
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
    response = request.execute()
    print(f"Uploaded to YouTube! Video ID: {response['id']} (privacy: {PRIVACY_STATUS})")


def main() -> None:
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    topic = pick_next_topic()
    print(f"Topic: {topic}")

    script_data = generate_script(topic)
    print(f"Title: {script_data['title']}")

    audio_path = WORK_DIR / "voice.mp3"
    srt_path = WORK_DIR / "captions.srt"
    asyncio.run(create_voiceover_and_srt(script_data["script"], audio_path, srt_path))

    clips = download_pexels_clips(script_data["keywords"], WORK_DIR)
    build_video(clips, audio_path, srt_path, FINAL_VIDEO)

    upload_to_youtube(FINAL_VIDEO, script_data["title"], script_data["description"])
    mark_topic_used(topic)
    print("All done!")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
