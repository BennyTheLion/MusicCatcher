# MusicCatcher v0.9.5 — VPS compatibility

VPS Docker mode now keeps Settings visible even when Telegram is disabled. The
Telegram integration is optional, and requires a private, separately enrolled
server browser profile, application HTTP authentication and explicit per-job
authorization. It is disabled by default. Local Windows mode retains its
existing browser profile and localhost-only policy; local filesystem saves are
never allowed in VPS mode.

See `VPS-0.9.5.md` for deployment, private enrollment, verification and rollback.
The older Windows-only instructions below remain valid for local operation.

# MusicCatcher v0.8.2 — Spotify-first Telegram automation

A private, mobile-friendly web application built on the supplied MusicCatcher
commit 2d68f7480e5106cd36f3100aebce3a9c3e256d87.

## Workflow

1. Tap Identify, allow the microphone and listen for up to 30 seconds, or enter the exact
   artist and track manually. Existing ShazamIO recognition is unchanged.
2. The app checks its private saved library and searches Jamendo and Audius for
   an exact artist/title match with download enabled. It tries authorized
   provider files; it does not download a similarly named song.
3. A single background worker downloads and validates the file using FFprobe,
   preserves an existing MP3 without re-encoding, or converts other accepted
   audio to MP3 with FFmpeg. Encoding at 320 kbps cannot improve source quality.
4. The browser polls the job for progress. A completed job provides an
   authenticated same-origin attachment. If automatic save is selected, the
   filename dialog opens for five seconds; unchanged names save automatically.
   Editing stops the countdown until Save MP3 is pressed. Cancel stops the
   device download (it does not delete the saved server library file).
   A visible retry link remains if the browser requires a user gesture.
5. The file is saved in the server library, so future exact matches need no
   provider lookup. The library also lists saved tracks for repeat downloads.

No Telegram or n8n is needed for the existing authorized provider downloads. Optional Telegram attachment intake is now available. The app does not offer YouTube stream extraction
or attempt to circumvent provider restrictions. When no file is available,
it offers discovery links. Optional official YouTube Data API search supplies
candidate playback links only; a video match is not proof that a file is
available for download. A paid store link likewise is not a purchased file.

## New in v0.8.2
The no-key ListenBrainz Labs metadata lookup runs first and validates the
returned Spotify track on its public canonical page, matching the artist and
full title, and album when recognized. The first verified result is chosen in
provider order; identical credits can still represent different releases.
Other catalog services remain fallback options. DeezLoad's default username
is DeezLoadApp (existing environment overrides remain supported).
YouTube links go only to the authorized conversion fallback, not DeezLoad.
The bot may still require human verification; no CAPTCHA is bypassed.
No Spotify credentials, audio extraction or subscription is used for this
metadata lookup.

## New in v0.8.1
Public YouTube matching now accepts presentation-only suffixes such as (Audio)
or (Official Music Video) and both artist/title orderings while preserving
remix/live/version distinctions. Public search examines up to ten results.
Spotify and YouTube match diagnostics and job-state logging are enabled.
No duplicate YouTube search when the first lookup finds no candidate.
## New in v0.8.0

Use StartMusicCatcherTelegram.bat and open localhost:8765. Enable the
authorized DeezLoad checkbox once on the page. Each recognition or manual
search then checks the library, looks for an exact Spotify catalog match,
falls back to public YouTube metadata search, sends the selected link to
DeezLoad, and waits for a new matching MP3 attachment. Metadata and (when
available) duration are checked using FFprobe. Older or unrelated attachments
are rejected. A bot requiring an undiscovered interactive prompt may time out.

If DeezLoad fails, an exact YouTube link is considered for normal MP3 conversion
only if YouTube metadata lists a Creative Commons license or its ID has been
explicitly listed by the owner in MUSICCATCHER_APPROVED_VIDEO_IDS (comma-separated).
No credentials or anti-bot bypasses are used. A downloadable source must actually
be available. yt-dlp and FFmpeg are already part of the project.

If MUSICCATCHER_PUBLIC_BASE_URL is a deliberately configured HTTPS origin
forwarding to this same local server, conversion uses an expiring random capability
link for URL Uploader, and verifies the returned bytes. The capability is revoked
immediately after use. Without that public origin, the converted file is saved
directly (Telegram cannot retrieve localhost). If conversion is unavailable,
existing authorized Jamendo/Audius/direct MP3 sources remain a final fallback.
No paid Spotify account is required for the public lookup path. The local Telegram
account must already be signed into the existing Playwright profile. The bot
username defaults to deezload2bot and can be changed with MUSICCATCHER_DEEZLOAD_BOT.

The five-second filename dialog remains. On Windows in the local Telegram launcher, the app writes directly to your Windows Downloads known folder, avoids overwriting files, and displays the exact saved path. On other devices the browser download path is not available; it shows the requested name and browser Downloads/Files destination. Keep the server local
for testing. This release has not been pushed to Git or deployed to a VPS.

## New in v0.7.5

Without Spotify credentials, MusicCatcher looks for exact Spotify track URLs
in the public MusicBrainz recording catalog. No paid account or API key is
needed for non-commercial lookup. Artist and version must match exactly.
Not all recordings have a Spotify URL relationship. Missing or unreachable
catalog entries retain the manual Spotify search link. This is metadata
discovery, not a new audio source. Automatic MP3 downloads still require an
authorized source such as Jamendo or Audius. No Git/VPS deployment performed.

## New in v0.7.4

Spotify lookup now recognizes equivalent version suffixes, such as
"(2023 mix)" and "- 2023 mix", without substituting a different remix.
For each exact catalog match, the interface offers Send Spotify link to
Telegram. In local Telegram mode, after user confirmation of an authorized
use, the server rechecks the exact track ID and sends the public track link
to @deezload2bot through the existing signed-in Playwright browser profile.
The server verifies a new outgoing message before reporting sent. This
is link sharing only, not automated stream extraction or MP3 delivery from
Spotify. No automated action is taken on the bot's response. A Spotify
subscription does not grant permission to extract downloadable MP3 files.
The bot's availability, current interface and response are not verified by
this offline release. The public audio transport of v0.7.3 remains separate.

Spotify Client ID and Client Secret are optional for official Spotify API lookup; v0.7.5 adds a free catalog fallback.
Configure them privately in the Windows launch shell and use the Telegram
launcher. No API keys or browser accounts included in the archive.
No Git push or VPS deployment has been performed.

## New in v0.7.3

StartMusicCatcherTelegram.bat enables the local Telegram download transport.
Regular StartMusicCatcher.bat retains the direct provider workflow (unless
you deliberately set MUSICCATCHER_TELEGRAM_ENABLED in your environment).
After recognition or manual search, an exact match from a supported provider
is required. The worker obtains a trusted reference MP3 and sends only the
public authorized URL to @uploadbot using your existing Playwright profile.
It waits for a fresh inbound audio/file attachment, uses Telegram's normal
Download menu, and verifies identical bytes to the provider reference.
The verified attachment enters the usual library and timed save dialog.
The reference is temporary and deleted; this intentionally transfers the
public file twice to verify identity. A bot failure is reported, not silently
replaced by an ordinary download. Existing library entries are reused.

Use the Telegram launcher only on your local signed-in Windows PC.
Playwright Chromium and the earlier browser_profile are prerequisites.
Close any other Playwright test using the same profile. Data sent to the bot
is limited to public fixed provider URLs (no credentials, private links or
streaming-page URLs). A Spotify or YouTube catalog link is not an authorized
MP3 download. When there is no matching downloadable source, nothing is sent
to Telegram. This change does not create a universal commercial music source.
The @uploadbot interaction for a new generalized track has not been live
tested; interface selectors can change. Existing local SoundHelix test
was previously verified.

See the earlier SoundHelix example. To test the integrated workflow without
using an already-cached track, set a separate temporary library directory
before starting the Telegram launcher:

    $env:MUSICCATCHER_LIBRARY_DIR = Join-Path $env:LOCALAPPDATA "MusicCatcher-Telegram" | Join-Path -ChildPath "integration-library"
    .\StartMusicCatcherTelegram.bat

Search SoundHelix / Song 1, wait for Telegram and the five-second dialog.
Remove the process environment variable when done to return to your normal
library. No Git or VPS deployment is included.

## New in v0.7.2

Recognition uses three separate eight-second clips (approximately 8, 16 and
24 seconds after microphone access). Each completed clip is sent to the
recognition service while the next clip records. Recording and pending
requests stop immediately on the first match; artist/title appear and the
normal download search starts. If no match is received by 30 seconds, the
UI stops and displays a new-attempt message. The final six seconds allow the
last recognition response to arrive without recording unnecessary audio.
The deadline begins when microphone access is granted; a browser permission
prompt is outside the countdown. Backgrounded browser tabs may throttle
timers; late matches are ignored even when the timer runs late.
Each recognition API call has a bounded conversion and recognition budget.
The audio format is finalized per clip, rather than sending incomplete chunks.

Test the timer logic locally:

    node tests/recognition_window.test.js

## New in v0.7.1

The Import MP3 form and its frontend event handlers were removed at the
user's request. The recognition, manual search, automatic download,
five-second save dialog and Saved music library are unchanged.
The private import API is retained solely for existing command-line tools
and compatibility; it is no longer exposed as a form in the web interface.

## New in v0.7.0

- Every browser MP3 save (recognition, manual search, library, or imported file)
  uses the same five-second filename dialog. Default name: Artist - Track.mp3.
  Editing, including Hebrew filenames, pauses the timer. A valid name without
  an extension gets .mp3. Cancel stops the pending download.
- Server validates the requested filename and sets the attachment header;
  this never changes the library's internal storage name or file content.
- The web UI reports the requested filename and tells the user to inspect
  Downloads / Files. Browser security does not expose the actual device path
  or completion of a normal attachment download. Browser/OS controls the
  location, duplicate handling, and whether an automatic download is permitted.
- Local Windows Telegram capture now checks MP3 format before saving, shows
  the five-second dialog, saves without overwriting an existing file and
  displays its exact path. It can then import the authorized attachment.
- The tested URL Uploader SoundHelix flow is included separately as
  tools/telegram_demo.py. It opens @uploadbot, sends the fixed authorized
  demo URL, waits for a fresh matching message, downloads it, verifies bytes
  against the previously verified local reference, and shows the save dialog.
  This is not a general streaming-site or unattended server downloader.
  Third-party bot sessions, availability and DOM may change.
- Ordinary authorized provider downloads use the direct API path (no Telegram
  login or duplication required); Spotify and YouTube remain discovery links.
  Files with download permission can also be imported into the private library.

### Run the local Telegram demo

Close other Playwright instances using the same profile. From the project:

    & .\.venv\Scripts\python.exe tools/telegram_demo.py

The default reference is the existing
%LOCALAPPDATA%/MusicCatcher-Telegram/downloads/20261218_101317.mp3.
If it was moved, specify --reference with the verified file path.
The tool expects the earlier SoundHelix chat history and logged-in profile.
It does not automatically identify arbitrary music in Telegram.
The full browser workflow was tested on your Windows PC in the earlier
prototype; this packaged variant has not been live-tested against Telegram.
No Telegram credentials, API keys, downloaded audio or profiles are included.

### Local acceptance tests before Git or deployment

1. Start the app locally. Search SoundHelix / Song 1. Let the five-second
   dialog expire; check your browser's Downloads folder.
2. Repeat and change the filename within five seconds. Wait more than five
   seconds, then press Save MP3. Check that the edited name is used.
3. Test Cancel. Check that the server library still has the file and no new
   device download was requested.
4. Run the separate local Telegram demo if desired. Try editing its filename
   and saving twice to verify the numbered duplicate name.
5. Test your own authorized track, using recognition or manual search. If a
   provider has no downloadable match, import an audio file you are authorized
   to save, or use the discovery links to find an authorized source.

Git and VPS deployment have deliberately not been performed.

## Existing v0.6.0 functionality

- Official Spotify catalog lookup after recognition or manual search. Exact
  title and artist matches only; alternative versions are not automatically
  substituted. Multiple exact-looking candidates are displayed for review.
  Spotify track links are for identification/playback, not direct MP3 downloads.
- The private command-line import tool accepts an audio file you have permission to
  store (including a file already saved from Telegram). The server validates
  actual audio with FFprobe, preserves the original bytes, checks storage
  limits, and refuses to overwrite existing tracks. The artist/title are
  user-confirmed labels; the server does not prove that the file is that song.
- Use **Save MP3 to device** in the private library on the phone after importing.
  No Telegram authentication material is uploaded to the VPS.
- The optional local Playwright bridge preserves the previously tested browser
  profile. It captures a user-selected normal Telegram attachment download and
  forwards the file to the library. It does not automatically request audio
  from streaming links, press unknown bot buttons, or extract restricted media.
  The current release still requires user selection and confirmation for this
  Telegram path. Existing Jamendo/Audius automatic downloads are unchanged.

### Spotify configuration (optional)

Create an app at https://developer.spotify.com/dashboard, subject to Spotify
developer access rules. Copy the Client ID and Client Secret into the private
VPS .env as SPOTIFY_CLIENT_ID and SPOTIFY_CLIENT_SECRET. Never commit them.
For local testing, use process environment variables; do not type secrets into
the chat. Without credentials the public MusicBrainz catalog and manual search link are available.
Recreate the Docker service to load new credentials.

### Import a Telegram file already downloaded to your PC

The web import form has been removed. If necessary for an existing authorized
audio file, use the local command-line tool (run in PowerShell in the project):

    & .\.venv\Scripts\python.exe tools/import_mp3.py "C:\path\to\authorized.mp3" --server "http://127.0.0.1:8765" --artist "SoundHelix" --title "Song 1"

For your VPS, substitute the current private HTTPS tunnel URL. The script
prompts for the server password without displaying it; it does not store it.

### Optional browser-to-library capture

The existing Playwright browser profile on Windows is reused, so do not run
two Playwright browser instances using that profile simultaneously. Install
Playwright locally if necessary (not in the VPS Docker image):

    & .\.venv\Scripts\python.exe -m pip install playwright
    & .\.venv\Scripts\python.exe -m playwright install chromium

Run:

    & .\.venv\Scripts\python.exe tools/capture_telegram.py --server "http://127.0.0.1:8765" --artist "SoundHelix" --title "Song 1"

Open the bot chat containing the matching authorized audio attachment;
confirm the selection, then click its normal download button. The bridge
saves the MP3 locally and runs the authenticated import tool. Your original
download remains on your PC if server upload fails. This bridge is not a
headless or unattended bot downloader and has not been live-tested in this
workspace. The user should not move the browser profile to a publicly exposed
server.

## Install on the existing Windows project

Keep the repository, its .git folder, virtual environment, and local
credentials. Stop the old server first. Extract this archive over the existing
project folder, not into a new nested subfolder. Inspect the diff before
committing. No existing credentials, browser profiles, recordings, or music are included.
The production requirements are unchanged.

From PowerShell in C:\Projects\MusicCatcher:

    & .\.venv\Scripts\python.exe -m compileall -q app
    .\StartMusicCatcher.bat

Open http://127.0.0.1:8765. If that port is already occupied, stop the previous
server or use another local port. Try the manual search below first.

## VPS upgrade

Commit the updated project on feature/mp3-download, push, then on the VPS:

    cd /opt/musiccatcher
    git status --short
    git branch --show-current
    git pull --ff-only && docker compose up -d --build musiccatcher
    docker compose ps
    curl -fsS http://127.0.0.1:8765/api/health

Before running the pull, verify the expected branch and a clean worktree.
The existing .env and authentication configuration are preserved. The updated
Compose definition creates a persistent named volume musiccatcher-library
(in the Compose project namespace) at /data/music-library, owned by the
unprivileged app user. The library survives normal container recreation.
Do not use docker compose down -v unless you intend to remove stored files.
The Cloudflare tunnel can remain running; keep Basic authentication and HTTPS.

Optional environment variables in your private .env (never commit it):

- JAMENDO_CLIENT_ID: existing Jamendo Client ID.
- AUDIUS_API_KEY: optional official key; useful if read-only access requires one.
- YOUTUBE_API_KEY: optional Google Cloud YouTube Data API v3 key. Restrict the
  key to YouTube Data API v3; preserve server-side secrecy. Enable that API
  first. If no key exists, ordinary YouTube search links still appear.
- MUSICCATCHER_MAX_LIBRARY_BYTES: total saved MP3 quota (default 2147483648,
  2 GiB). Set higher deliberately if needed.
- MUSICCATCHER_MAX_AUDIO_BYTES: individual file limit (default 350 MiB;
  set in your private .env for Compose). Disk space must accommodate intermediate
  files plus the library.

After a .env change, recreate the service with docker compose up -d.
For Windows, export optional keys as process environment variables before
starting the server; the .bat file does not parse .env.

## Live smoke test

Enter artist CyberMoripy and title CyberMoripy presents THE BEST OF SUPER
PSYTRANCE. When tested earlier, Audius offered an original 320 kbps MP3 about
247 MiB. Availability may change. Alternatively, TriFace / Apologies is a
known Jamendo sample, provided the client ID is configured. SoundHelix /
Song 1 is the explicit direct audio test. These are separate manual tests;
the app never substitutes them for a recognized song.

Search DEKEL / Luna: if not available from either provider, the app must show
No authorized downloadable match and offer clearly labeled discovery links.
No unrelated sample download should appear.

Test auto-save with your phone browser over the current HTTPS tunnel. An
automatic browser download may be blocked; tap the Save MP3 link if so.

## Testing

The supplied source was updated without changing its locked production
requirements. Offline unit/integration tests exercise provider filtering,
job queuing, file validation/conversion with real FFmpeg, cache reuse, Basic
authentication, HTTP attachments, no-match behavior and destination checks.
Install optional test dependency httpx if absent:

    python -m pip install -r requirements-dev.txt
    python -m unittest discover -s tests -v

Optional actual Chromium browser smoke test (local synthetic audio only):

    python -m pip install playwright
    python -m playwright install chromium
    python tests/browser_smoke.py

If using a system Chromium on Linux, set CHROMIUM_PATH to its executable.
The browser test checks the five-second delay, edited Unicode filename,
preserved content and cancellation. No real Telegram account is used.
It was supplied but could not run in the packaging environment because the
Chromium executable was missing. The deterministic JavaScript logic tests
passed using a minimal DOM/timer double:

    node tests/save_dialog.test.js

26 Python tests passed, including real FFmpeg conversion, API attachment
headers, name validation and exclusive local saves.

Some tests use mocks for network/recognition dependencies when unavailable;
these are not live internet or mobile device tests. Check Python and
JavaScript syntax with compileall and node --check app/static/app.js.

## Limits / design choices

- This is a single-user private app; the queue permits six active/pending jobs
  with one worker. Job tracking is in memory; restart interrupts active jobs
  and clears status. Completed files persist. Retry unfinished jobs.
- No arbitrary client URLs are accepted by the download job API. Initial
  sources must be returned by an exact match from a supported provider.
  Redirects use HTTPS, public-IP DNS checks and TLS hostname validation.
- Audius initially supports only provider-declared original, public MP3s;
  the converter is available for validated audio from supported providers.
- Search provider errors are indicated separately from lack of matches.
- The file size and bitrate are measured, not inferred from filename. The
  application does not guarantee original studio quality, availability of
  every song, purchase automation or a universal free music catalog.
- This release has not been deployed to your VPS, tested live against
  providers, or verified on a real phone in this workspace.
