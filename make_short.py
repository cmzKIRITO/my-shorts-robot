"""
Automated YouTube Shorts Generator (Gemini + gTTS Reliable Edition)
Pipeline: Topic -> Gemini Script -> gTTS Voice + Timed Captions -> Animated 9:16 Video (FFmpeg) -> YouTube Upload (optional)
"""
import json
import os
import random
import re
import subprocess
import sys
from pathlib import Path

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

THEMES = [
    ("0x0f172a", "0x38bdf8", "0x1e293b"),  # Midnight Blue + Sky
    ("0x18181b", "0xa78bfa", "0x27272a"),  # Charcoal + Violet
    ("0x06201b", "0x34d399", "0x0f352e"),  # Deep Forest + Emerald
    ("0x1f1420", "0xf472b6", "0x312033"),  # Dark Plum + Pink
    ("0x1c1917", "0xfbbf24", "0x292524"),  # Warm Slate + Amber
]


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
  "script": "Spoken narration only (70-95 words). Start with a 1-sentence hook. No emojis, no stage directions, no markdown."
}}
"""
    response = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=prompt,
    )
    raw = response.text.strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.MULTILINE).strip()
    data = json.loads(raw)
    if not all(k in data for k in ("title", "description", "script")):
        raise ValueError(f"Unexpected JSON format from Gemini: {data}")
    return data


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


def format_srt_time(seconds: float) -> str:
    ms = int(round((seconds - int(seconds)) * 1000))
    total = int(seconds)
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def create_voiceover_and_srt(text: str, audio_path: Path, srt_path: Path) -> float:
    tts = gTTS(text=text, lang="en", slow=False)
    tts.save(str(audio_path))
    duration = get_audio_duration(audio_path)

    words = text.split()
    chunks = [" ".join(words[i:i + 6]) for i in range(0, len(words), 6)]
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


def build_video(title: str, audio_path: Path, srt_path: Path, duration: float, output_path: Path) -> None:
    bg_color, accent_color, card_color = random.choice(THEMES)

    title_file = WORK_DIR / "title.txt"
    words = title.split()
    lines, current = [], ""
    for w in words:
        if len(current) + len(w) + 1 <= 24:
            current = f"{current} {w}".strip()
        else:
            lines.append(current)
            current = w
    if current:
        lines.append(current)
    title_file.write_text("\n".join(lines[:3]), encoding="utf-8")

    title_path_escaped = str(title_file.resolve()).replace("\\", "/").replace(":", "\\:")
    srt_escaped = str(srt_path.resolve()).replace("\\", "/").replace(":", "\\:")

    sub_style = (
        "FontName=DejaVu Sans,FontSize=20,Bold=1,"
        "PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,"
        "Outline=2,Alignment=2,MarginV=360"
    )

    vf = ",".join([
        f"drawbox=x=70:y=260:w=940:h=1400:color={card_color}@0.92:t=fill",
        f"drawbox=x=70:y=260:w=940:h=12:color={accent_color}@1.0:t=fill",
        f"drawbox=x=0:y=0:w='iw*t/{duration:.3f}':h=14:color={accent_color}@1.0:t=fill",
        (
            f"drawtext=fontfile={FONT_BOLD}:textfile='{title_path_escaped}':"
            f"fontcolor=white:fontsize=56:line_spacing=18:"
            f"x=(w-text_w)/2:y=380"
        ),
        f"drawbox=x=240:y=660:w=600:h=6:color={accent_color}@0.85:t=fill",
        (
            f"drawtext=fontfile={FONT_BOLD}:text='QUICK EXPLAINER':"
            f"fontcolor={accent_color}:fontsize=28:"
            f"x=(w-text_w)/2:y=1540"
        ),
        f"subtitles='{srt_escaped}':force_style='{sub_style}'",
    ])

    subprocess.run(
        [
            "ffmpeg", "-y",
            "-f", "lavfi", "-i", f"color=c={bg_color}:s=1080x1920:r=30:d={duration:.2f}",
            "-i", str(audio_path),
            "-vf", vf,
            "-c:v", "libx264", "-preset", "medium", "-crf", "21", "-pix_fmt", "yuv420p",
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

    script_data = generate_script(topic)
    print(f"Title: {script_data['title']}")

    audio_path = WORK_DIR / "voice.mp3"
    srt_path = WORK_DIR / "captions.srt"
    duration = create_voiceover_and_srt(script_data["script"], audio_path, srt_path)

    build_video(script_data["title"], audio_path, srt_path, duration, FINAL_VIDEO)

    upload_to_youtube(FINAL_VIDEO, script_data["title"], script_data["description"])
    mark_topic_used(topic)
    print("All done!")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
