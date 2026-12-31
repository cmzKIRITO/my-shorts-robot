"""
One-time helper to get your YouTube upload token.
Run this ONCE on your computer after placing client_secret.json in this folder:
    pip install google-auth-oauthlib
    python get_youtube_token.py
"""
import json
from pathlib import Path
from google_auth_oauthlib.flow import InstalledAppFlow

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]
SECRET_FILE = Path("client_secret.json")

if not SECRET_FILE.exists():
    raise FileNotFoundError(
        "Missing client_secret.json! Download your Desktop OAuth client JSON "
        "from Google Cloud Console and save it in this folder as client_secret.json."
    )

with SECRET_FILE.open("r", encoding="utf-8") as f:
    client_data = json.load(f)

creds_section = client_data.get("installed") or client_data.get("web")
flow = InstalledAppFlow.from_client_secrets_file(str(SECRET_FILE), SCOPES)
creds = flow.run_local_server(port=0, prompt="consent", access_type="offline")

print("\nCopy these 3 values into GitHub -> Settings -> Secrets -> Actions:\n")
print(f"YOUTUBE_CLIENT_ID={creds_section['client_id']}")
print(f"YOUTUBE_CLIENT_SECRET={creds_section['client_secret']}")
print(f"YOUTUBE_REFRESH_TOKEN={creds.refresh_token}")
print("\nDone! Keep these secret and do NOT commit client_secret.json to GitHub.")
