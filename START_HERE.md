# Your Automated YouTube Shorts Robot — Start Here

I can't press buttons inside your computer or accounts, so this folder has **everything** your robot needs. Once you upload it to GitHub, **GitHub's free computer in the sky** installs all the tools for you and builds a new vertical video automatically every day.

---

## Step 1: Put this folder on GitHub (2 minutes)

1. Go to **github.com** and sign in (or create a free account).
2. Click the **+** button in the top-right corner and choose **New repository**.
3. Name it `my-shorts-robot`, set it to **Private**, and click **Create repository**.
4. Click **uploading an existing file** on the next screen.
5. Unzip `youtube-shorts-robot.zip` on your computer and drag **all the files and the `.github` folder** inside into GitHub.
   - Tip: If you can't see `.github` on a Mac, press `Cmd + Shift + .` to show hidden folders. On Windows, check **View → Show → Hidden items**.
6. Click **Commit changes** at the bottom.

---

## Step 2: Get your 2 free "library cards" (API keys)

1. **Gemini Key** (writes the scripts):
   - Go to **aistudio.google.com**, sign in with Google, and click **Get API key → Create API key**. Copy it.
2. **Pexels Key** (grabs free video clips):
   - Go to **pexels.com/api**, create a free account, and click **Your API Key**. Copy it.

---

## Step 3: Paste your keys into GitHub's locked drawer

1. In your `my-shorts-robot` repository on GitHub, click **Settings** (top menu).
2. On the left side, click **Secrets and variables → Actions**.
3. Click **New repository secret** and add these two:
   - Name: `GEMINI_API_KEY` → Value: *(paste your Gemini key)*
   - Name: `PEXELS_API_KEY` → Value: *(paste your Pexels key)*

---

## Step 4: Test your first video! (No YouTube setup needed yet)

1. Click **Actions** in the top menu of your GitHub repository.
2. If prompted, click **I understand my workflows, go ahead and enable them**.
3. On the left, click **Daily YouTube Short**.
4. Click **Run workflow → Run workflow**.
5. Wait about 2–3 minutes until you see a **green checkmark**.
6. Click that run, scroll down to **Artifacts**, and click **`generated-short`** to download and watch your video!

---

## Step 5 (Optional): Let the robot upload straight to YouTube

Once you like how your test videos look, connect your YouTube channel:

1. Go to **console.cloud.google.com** and create a new project.
2. Search for **YouTube Data API v3** and click **Enable**.
3. Go to **APIs & Services → Credentials → Create Credentials → OAuth client ID** (choose **Desktop app**).
4. Download the JSON file, rename it to `client_secret.json`, and run `python get_youtube_token.py` once on your computer.
5. It will open a Google sign-in window where you click **Allow**, then print 3 values:
   - `YOUTUBE_CLIENT_ID`
   - `YOUTUBE_CLIENT_SECRET`
   - `YOUTUBE_REFRESH_TOKEN`
6. Paste those 3 into **GitHub → Settings → Secrets and variables → Actions**.

From that day on, every new video will automatically upload to your YouTube channel as **Private** so you can give it a quick look and press Publish!

---

## How to add more video ideas

Open `topics.txt` on GitHub, click the pencil icon (Edit), and add one simple topic per line. The robot picks one new topic each day and tracks finished ones in `used_topics.txt`.
