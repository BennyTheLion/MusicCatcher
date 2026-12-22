# MusicCatcher v0.9.5 – VPS release

This patch applies to the committed v0.9.4 source (bfadec6). Apply to your
existing Git repository, not to an empty directory. It does not replace your
.env, Windows launchers, tools, or music library. No credentials are included.

## Release / deployment

1. On your Windows PC, download and extract the delivery ZIP. PowerShell:

       cd C:\Projects\MusicCatcher
       git status --short
       git apply --check C:\path\to\MusicCatcher-v0.9.5.patch
       git apply C:\path\to\MusicCatcher-v0.9.5.patch

   Stop if the working tree contains unrelated changes or the patch check fails.
   Replace the patch path with its actual location. Review git diff and stage
   only the listed patch files. Commit, push your feature/mp3-download branch,
   and tag the tested release v0.9.5 if that tag is not already in use.

       git add Dockerfile docker-compose.yml README.md VPS-0.9.5.md app/main.py app/services/deezload.py app/services/telegram_share.py app/services/telegram_transport.py app/services/telegram_enroll.py app/static/app.js app/static/index.html tests/test_vps_mode.py tests/browser_vps_settings_smoke.py
       git commit -m "Release v0.9.5 - authenticated VPS mode"
       git tag v0.9.5
       git push origin feature/mp3-download
       git push origin v0.9.5

2. VPS: do not remove existing volumes or run docker compose down -v.
   Use a new rollback image tag, preserve .env, and keep a backup of the library
   if needed. The existing Docker volume name is unchanged.

       cd /opt/musiccatcher
       git status --short
       docker image tag "$(docker inspect musiccatcher --format '{{.Image}}')" musiccatcher-rollback:pre-v0.9.5
       git fetch origin --tags
       git merge --ff-only v0.9.5
       docker compose config --quiet
       docker compose build musiccatcher
       docker compose up -d musiccatcher
       docker compose ps
       docker compose logs --tail=50 musiccatcher

   Stop on error. Build may take several minutes and requires outbound access to
   Python packages, Debian packages and Playwright's Chromium distribution.
   The image now includes Playwright + Chromium and is larger than v0.9.4.

3. Open https://72.60.33.96:8443 and hard refresh (Ctrl+F5). Settings must be
   visible; it should report that Telegram is disabled. Existing independent
   features, including the library and browser downloads, should still work.
   Open /api/mode in the authenticated browser. Expect version "0.9.5",
   deployment "server", telegram false, telegram_status "disabled",
   local_save false. Do not change Nginx or disable authentication.

## Optional private Telegram enrollment

Only do this if you want a VPS-hosted Telegram session. It is a new, dedicated
sign-in; do not upload or copy the Windows Telegram browser profile, passwords,
codes or session files to chat, GitHub or the public web. The persistent Docker
volume contains sensitive session data and must be kept private. Prefer a
dedicated account used only for this purpose. Only request audio you are
authorized to obtain. Telegram bot availability / matching is not guaranteed.

1. Start the DeezLoad and scdlbot conversations in your Telegram app on your phone.
   With MUSICCATCHER_TELEGRAM_ENABLED=false (the default) and the app running,
   start enrollment in your VPS terminal:

       cd /opt/musiccatcher
       docker compose exec musiccatcher python -m app.services.telegram_enroll

   Keep this terminal open. The operator-only script uses headless Chromium and
   attempts to capture only the login QR to a private temporary file. If the QR
   appears, open a second VPS shell:

       umask 077
       docker cp musiccatcher:/tmp/musiccatcher-telegram-qr.png /root/musiccatcher-telegram-qr.png
       chmod 600 /root/musiccatcher-telegram-qr.png

   Then from your Windows PowerShell:

       scp root@72.60.33.96:/root/musiccatcher-telegram-qr.png .
       Invoke-Item .\musiccatcher-telegram-qr.png

   Scan it using Telegram on the phone (Settings > Devices > Link Desktop
   Device). The QR expires quickly; repeat the copy if it refreshes. For
   two-step verification, the private VPS terminal may prompt for a password;
   enter it there only, never in chat. The enrollment command confirms an
   authenticated DeezLoad composer before writing a readiness marker. Telegram
   Web's login interface can change; if no QR appears or enrollment fails, stop
   and send only the non-sensitive terminal error. Do not expose a remote debug
   port or bypass sign-in.

   After completing or canceling, remove both copied QR files:

       # VPS
       rm -f /root/musiccatcher-telegram-qr.png

       # Windows PowerShell
       Remove-Item .\musiccatcher-telegram-qr.png

2. Once the enrollment script confirms success, edit /opt/musiccatcher/.env and
   set MUSICCATCHER_TELEGRAM_ENABLED=true (one assignment only). Recreate:

       docker compose config --quiet
       docker compose up -d --force-recreate musiccatcher
       docker compose ps

   In the authenticated browser, /api/mode should now report telegram true,
   telegram_status "ready", local_save false. Settings allows selecting the
   enabled bot(s), Spotify First / YouTube First / Smart Mode and fallback.
   Confirm explicit consent for each download. A readiness marker only means
   initial enrollment succeeded; a session may later expire.

3. For re-enrollment, disable the flag in .env, recreate the container, then
   rerun the operator enrollment. Do not run enrollment concurrently with bot
   jobs. The profile remains in the separate named volume. To revoke access,
   remove the VPS session in Telegram Settings > Devices and disable the flag.

## Rollback

If the v0.9.5 runtime fails, keep the volumes and .env. Restore the prior Git
release in a clean working tree or separate checkout, restore the image
tag/musiccatcher-musiccatcher name and recreate with the v0.9.4 compose file.
For example, from the same clean repository after stopping active download jobs:

    git switch --detach v0.9.4
    docker image tag musiccatcher-rollback:pre-v0.9.5 musiccatcher-musiccatcher
    docker compose up -d --no-build --force-recreate musiccatcher

Do not use a destructive reset. If the working tree is modified, stop and review.
The HTTPS endpoint stays unchanged.

## Test coverage / limitations

47 offline Python tests passed (including five new VPS authorization tests).
One existing test module could not import tools.save_local because the source
export omitted the tools directory. Recognition-window and save-dialog JS
tests passed. The new mobile-sized browser smoke test is included, but the
execution environment lacked a working Chromium binary; it was not run to
completion. Docker build and real Telegram login / bot downloads must be
verified on the VPS. No live Telegram account was used by the tests.
The existing optional public relay, which requires HTTPS port 443, was not
changed; the new Telegram catalog bot routing does not require configuring it.
IP certificate renewal remains separate from this release.
