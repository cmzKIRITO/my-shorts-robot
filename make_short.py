"""
Automated Viral-Style YouTube Shorts Generator (No Extra API Keys!)
Pipeline:
  Topic -> Gemini Hook/Loop Script + 4 Cinematic Image Prompts
        -> Free AI Images (Pollinations.ai, with safe fallback)
        -> Punchy gTTS Voiceover (1.12x pacing) + 2-3 Word Safe-Zone Captions
        -> FFmpeg Ken Burns Motion + Cuts + Progress Bar -> output/short.mp4
        -> YouTube Upload (optional, private by default)
"""
import json
import os
import random
import re
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import quote

import requests
from dotenv import load_dotenv
from google import genai
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from gtts import gTTS

load_dotenv()

ROOT = Path(__file__).parent
TOPICS_FILE = ROOT / "topics.txt"
USED_FILE = ROOT / "used_topics.txt"
WORK_DIR = ROOT / "work"
OUTPUT_DIR = ROOT / "output"
FINAL_VIDEO = OUTPUT_DIR / "short.mp4"

PRIVACY_STATUS = os.getenv("YOUTUBE_PRIVACY", "private")
FONT_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
STYLE_SUFFIX = (
    ", cinematic 3D digital art, dramatic lighting, vibrant colors, "
    "hyper-detailed, vertical portrait composition, no text, no watermark"
)
FALLBACK_BG = ["0x0f172a", "0x1e1b4b", "0x06201b", "0x1f1420"]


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


def generate_script_and_scenes(topic: str) -> dict:
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("Missing GEMINI_API_KEY environment variable.")

    client = genai.Client(api_key=api_key)
    prompt = f"""
Create a viral 25-to-35-second YouTube Short explaining: "{topic}"

Follow viral Shorts rules:
- Start with an immediate pattern-interrupt hook (NO greetings like "Hey guys" or "Today we'll learn").
- Write 75-95 crisp, curiosity-driven spoken words.
- End with a punchy payoff sentence that loops smoothly back into the hook.
- Create exactly 4 vivid visual scene descriptions (one per beat of the script) for AI image generation.

Return ONLY valid JSON with these exact keys:
{{
  "title": "Curiosity-gap title under 60 characters",
  "description": "2-sentence description with 3 hashtags",
  "script": "Spoken narration only. No emojis, no stage directions, no markdown.",
  "scenes": [
    "vivid concrete visual for hook scene",
    "vivid concrete visual for beat 2",
    "vivid concrete visual for beat 3",
    "vivid concrete visual for payoff scene"
  ]
}}
"""
    response = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=prompt,
    )
    raw = response.text.strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.MULTILINE).strip()
    data = json.loads(raw)
    if not all(k in data for k in ("title", "description", "script", "scenes")):
        raise ValueError(f"Unexpected JSON format from Gemini: {data}")
    data["scenes"] = data["scenes"][:4]
    return data


def get_duration(media_path: Path) -> float:
    result = subprocess.run(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(media_path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return float(result.stdout.strip())


def format_srt_time(seconds: float) -> str:
    ms = int(round((seconds - int(seconds)) * 1000))
    total = int(seconds)
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def create_voiceover_and_srt(text: str, audio_path: Path, srt_path: Path) -> float:
    raw_audio = WORK_DIR / "voice_raw.mp3"
    tts = gTTS(text=text, lang="en", slow=False)
    tts.save(str(raw_audio))

    subprocess.run(
        [
            "ffmpeg", "-y", "-i", str(raw_audio),
            "-af", "silenceremove=stop_periods=-1:stop_duration=0.25:stop_threshold=-40dB,atempo=1.12",
            "-c:a", "libmp3lame", "-q:a", "2",
            str(audio_path),
        ],
        check=True,
    )
    duration = get_duration(audio_path)

    words = text.upper().split()
    chunks = [" ".join(words[i:i + 3]) for i in range(0, len(words), 3)]
    total_chars = max(sum(len(c) for c in chunks), 1)

    t = 0.0
    srt_lines = []
    for idx, chunk in enumerate(chunks, start=1):
        chunk_dur = duration * (len(chunk) / total_chars)
        start = format_srt_time(t)
        end = format_srt_time(min(t + chunk_dur, duration))
        srt_lines.append(f"{idx}\n{start} --> {end}\n{chunk}\n")
        t += chunk_dur

    srt_path.write_text("\n".join(srt_lines), encoding="utf-8")
    return duration


def generate_scene_image(scene_prompt: str, out_path: Path, seed: int) -> bool:
    full_prompt = quote(scene_prompt + STYLE_SUFFIX)
    url = f"https://image.pollinations.ai/prompt/{full_prompt}?width=720&height=1280&seed={seed}&nologo=true"
    for attempt in range(2):
        try:
            resp = requests.get(url, timeout=60, headers={"User-Agent": "shorts-robot/1.0"})
            if resp.status_code == 200 and resp.headers.get("content-type", "").startswith("image/"):
                out_path.write_bytes(resp.content)
                return True
            print(f"Scene image attempt {attempt + 1} returned status {resp.status_code}; waiting...")
        except Exception as exc:
            print(f"Scene image attempt {attempt + 1} failed: {exc}")
        time.sleep(8)
    return False


def make_scene_clip(img_path: Path | None, clip_path: Path, clip_dur: float, zoom_in: bool, idx: int) -> None:
    fps = 30
    frames = max(int(round(clip_dur * fps)), 1)

    if img_path and img_path.exists():
        if zoom_in:
            z_expr = "min(zoom+0.0012,1.18)"
        else:
            z_expr = "if(eq(on,1),1.18,max(zoom-0.0012,1.0))"
        vf = (
            "scale=1280:2276:force_original_aspect_ratio=increase,crop=1280:2276,"
            f"zoompan=z='{z_expr}':d={frames}:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1080x1920:fps={fps},"
            "eq=contrast=1.08:saturation=1.15,"
            "drawbox=x=0:y=620:w=1080:h=680:color=black@0.28:t=fill"
        )
        subprocess.run(
            [
                "ffmpeg", "-y", "-i", str(img_path),
                "-vf", vf,
                "-t", f"{clip_dur:.2f}",
                "-an", "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
                str(clip_path),
            ],
            check=True,
        )
    else:
        bg = FALLBACK_BG[idx % len(FALLBACK_BG)]
        subprocess.run(
            [
                "ffmpeg", "-y",
                "-f", "lavfi", "-i", f"color=c={bg}:s=1080x1920:r={fps}:d={clip_dur:.2f}",
                "-an", "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
                str(clip_path),
            ],
            check=True,
        )


def build_video(scenes: list[str], audio_path: Path, srt_path: Path, duration: float, output_path: Path) -> None:
    clip_dur = duration / max(len(scenes), 1)
    clips: list[Path] = []
    base_seed = random.randint(1, 999999)

    for idx, scene_prompt in enumerate(scenes):
        print(f"Generating scene {idx + 1}/{len(scenes)}: {scene_prompt}")
        img_path = WORK_DIR / f"scene_{idx}.jpg"
        ok = generate_scene_image(scene_prompt, img_path, base_seed + idx)
        clip_path = WORK_DIR / f"clip_{idx}.mp4"
        make_scene_clip(img_path if ok else None, clip_path, clip_dur, zoom_in=(idx % 2 == 0), idx=idx)
        clips.append(clip_path)
        if idx < len(scenes) - 1 and ok:
            time.sleep(10)

    concat_list = WORK_DIR / "concat.txt"
    concat_list.write_text("\n".join(f"file '{p.resolve()}'" for p in clips), encoding="utf-8")

    srt_escaped = str(srt_path.resolve()).replace("\\", "/").replace(":", "\\:")
    sub_style = (
        "FontName=DejaVu Sans,FontSize=24,Bold=1,"
        "PrimaryColour=&H0000EAFF,OutlineColour=&H00000000,"
        "Outline=3,Shadow=1,Alignment=5,MarginV=0,MarginL=80,MarginR=180"
    )
    vf = (
        f"drawbox=x=0:y=0:w='iw*t/{duration:.3f}':h=12:color=0xFFEA00@1.0:t=fill,"
        f"subtitles='{srt_escaped}':force_style='{sub_style}'"
    )

    subprocess.run(
        [
            "ffmpeg", "-y",
            "-f", "concat", "-safe", "0", "-i", str(concat_list),
            "-i", str(audio_path),
            "-vf", vf,
            "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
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
            "categoryId": "27",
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

    script_data = generate_script_and_scenes(topic)
    print(f"Title: {script_data['title']}")

    audio_path = WORK_DIR / "voice.mp3"
    srt_path = WORK_DIR / "captions.srt"
    duration = create_voiceover_and_srt(script_data["script"], audio_path, srt_path)

    build_video(script_data["scenes"], audio_path, srt_path, duration, FINAL_VIDEO)

    upload_to_youtube(FINAL_VIDEO, script_data["title"], script_data["description"])
    mark_topic_used(topic)
    print("All done!")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
