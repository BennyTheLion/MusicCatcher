# MusicCatcher administration — development phase 1

## Deployment and first administrator

Apply the patch only in `/opt/musiccatcher-dev`. Rebuild the app and account bot using both development Compose files. The account schema migration runs at app startup, is additive, and leaves all accounts ordinary users by default.

After the app is healthy, list accounts from PostgreSQL and verify the intended ID before granting administrator access:

```sh
docker exec musiccatcher-dev-db psql -U musiccatcher -d musiccatcher -c "SELECT u.id,i.method,i.display_name,u.is_admin FROM mc_accounts.users u JOIN mc_accounts.identities i ON u.id=i.user_id ORDER BY u.id,i.method;"
```

For the verified account ID 1 only:

```sh
docker exec musiccatcher-dev-db psql -U musiccatcher -d musiccatcher -c "UPDATE mc_accounts.users SET is_admin=true WHERE id=1 RETURNING id,is_admin;"
```

Open `/account`, refresh and use the Administration dashboard link. The direct path is `/admin`. The Basic gate and an authenticated account are both required. Roles are never granted by email, display name, or client request. To revoke a role, set `is_admin=false` using the same verified ID. Every administrator request verifies the current database role; revocation takes effect on the next request.

## Scope

- Account count, accounts with unexpired sessions (not real-time presence), saved history count, actual private cached MP3 bytes and files, paginated account list.
- File and download-link TTL: 1–720 integer hours. The database setting wins over the environment default when present. The current default stays unchanged until the first save. Setting a new duration does **not** change already-published files or links. A file's expiry is set at publication.
- The last TTL change records timestamp and administrator ID. This is not a full activity audit log.
- PostgreSQL connected status and Telegram/SMTP configuration indicators, not delivery health checks.
- Storage counters exclude legacy files, other applications, and non-MP3 files. Counters are an instantaneous filesystem scan and can vary as files are downloaded or cleaned up.

No role editing, account blocking, per-user quotas, mass deletion, music delivery through Telegram, or activity audit log is implemented in this phase.

## Verification

In the DEV repository:

```sh
docker compose --env-file .env.dev -f compose.dev.yml -f compose.accounts.yml run --rm --no-deps -T -e ACCOUNT_PILOT_DB_TEST=true app sh -c 'python -m pip install --quiet --target /tmp/test-deps httpx2==2.18.1 && PYTHONPATH=/tmp/test-deps python - -v' < tests/test_admin.py
```

The database test rolls back its temporary account and cache-policy update. Verify the dashboard in an administrator session and a second ordinary account: the ordinary account must not see the administration link, and requesting `/admin` must return 403. The account app and downloads must remain available.

The previous account and private-library suites must also be rerun before release.
