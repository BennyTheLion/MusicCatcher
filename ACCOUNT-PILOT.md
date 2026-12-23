# MusicCatcher account pilot — DEV only

The official Telegram bot issues a six-digit code when the user opens a
challenge link and presses Start. Enter that code in the same browser that
requested it. Email uses SMTP with STARTTLS (port 587 by default); the option
is disabled until all SMTP variables are configured. Both flows create an
identity in the dedicated PostgreSQL schema and a separate account session.
Telegram and email identities are NOT automatically linked. The existing
HTTP Basic gate is mandatory, including for the account page; the new session
does not authorize any of the legacy app or library endpoints.

## Start
Requires the existing compose.dev.yml and .env.dev, which must remain ignored.
Add ACCOUNT_SECRET using openssl rand -hex 32, only once. The existing
TELEGRAM_BOT_USERNAME and TELEGRAM_BOT_TOKEN are required. Never print or
commit the env file. Run:
```sh
docker compose --env-file .env.dev -f compose.dev.yml -f compose.accounts.yml config --quiet
docker compose --env-file .env.dev -f compose.dev.yml -f compose.accounts.yml up -d --build
docker compose --env-file .env.dev -f compose.dev.yml -f compose.accounts.yml ps
docker compose --env-file .env.dev -f compose.dev.yml -f compose.accounts.yml logs --tail=50 account-bot
```
Use existing SSH tunnel and open http://localhost:8766/account. Telegram's bot
must not have an active webhook or a second polling consumer. Keep the
localhost-only binding and existing Basic gate. Do not use this compose
override for production; cookies allow HTTP for the localhost tunnel only.
To stop the bot: use the same two compose files and `stop account-bot`.
To inspect accounts without private identity values:
```sh
docker exec musiccatcher-dev-db psql -U musiccatcher -d musiccatcher -c "SELECT method,count(*) FROM mc_accounts.identities GROUP BY method;"
```

## Before production
Complete independent library ownership/authorization, onboarding and signup
policy, identity linking with reauthentication, session revocation, stronger
per-client and per-identity rate limiting, HTTPS-only cookies, secret
management, and end-to-end testing. This pilot is not a public signup system.
Use a dedicated SMTP account; do not send secrets in chat. No music download
or third-party Telegram transport is enabled by account login.

## Link a second sign-in method (DEV pilot only)

Sign out and sign in to the account whose ID should survive, then use the
link button within 15 minutes. Enter the second method's verification code
in the same browser. When a second empty pilot account already exists,
its identity moves to the current account and its old user row is removed
in the same transaction. All existing sessions for both accounts are
revoked and a fresh session is issued. There is no automatic matching by
name or email. Existing pre-upgrade sessions must sign in again.

Do not use this empty-account merge implementation once personal data or
libraries are added: design and test a data-aware migration first.

## Private track history and expiring cache — DEV

A personal session is now mandatory for the application and music APIs,
in addition to the existing Basic gate. Old pilot cookies will no longer
authorize the account; sign in again. Users are identified by server-verified
sessions only. The old shared library remains on disk, inaccessible in DEV.
Each private library uses music-library/users/<user_id>; history of successfully
prepared/imported tracks lives in mc_accounts.tracks. No file blob is in SQL.
The expiry and a unique download generation are assigned on publication.
The server rejects an expired URL, a URL from another account, and a URL
from an earlier generation. The cleanup worker removes expired MP3 and JSON
cache files every minute. The metadata remains until the user deletes it.
The existing global storage limit includes the private and legacy completed
MP3 stores. Temporary in-progress transfers can consume extra space.

Pass MUSICCATCHER_CACHE_TTL_HOURS from .env.dev to the app environment in
compose.accounts.yml (default 24, allowed 1–720). A change affects newly
prepared files; previously prepared files keep their recorded deadline.
Existing accounts with a separate identity cannot be merged after this
upgrade, because personal data may exist. Linking a new identity still
requires proof of both methods. Existing linked accounts are unaffected.
The old shared external Telegram download session is disabled in multi-user
mode. The official sign-in bot is unaffected. Recognition history, durable
per-user preferences, and public onboarding are separate future work.

Run the live DB test with the existing dev compose files:
    docker compose --env-file .env.dev -f compose.dev.yml -f compose.accounts.yml exec -T -e ACCOUNT_PILOT_DB_TEST=true app python - < tests/test_private_library.py
