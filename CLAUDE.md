# Social Bot Backend

## Context
Backend of the Social Bot suite, an omnichannel messaging and CRM platform (similar to Kommo or respond.io). Teams answer WhatsApp Business API, Messenger and Instagram messages from one app, with a separate inbox per channel, and manage contacts, a sales pipeline, appointments and notifications. It is multi-tenant: each tenant (business) has its own channel accounts, bots, users and data. The frontend talks only to this backend.

Channel connections (webhooks, sending, conversations, AI handlers) come from `wanps-core`, a sibling repo at `../wanps-core` (see its `README.md`). This repo consumes it and does not reimplement it.

## Stack
- Language / framework: Python >= 3.12, Django 5.2, Django REST Framework, SimpleJWT
- Database: PostgreSQL 16 (UUID primary keys, soft delete in `BaseModel`)
- Async / cache: Redis 7, Celery + Celery Beat
- API docs: drf-spectacular (`/api/docs/`, `/api/redoc/`)
- Infra / deployment: Docker (multi-stage `Dockerfile`, `docker-compose.yml` with db, redis, web, celery-worker, celery-beat)

## Commands
- Install dependencies: `make install` (`pip install -e ".[dev]"`)
- Run in development: `make run` (or `make docker-up`)
- Migrations: `make makemigrations` / `make migrate`
- Tests: `make test` (`make test-cov` for coverage, `make docker-test` in Docker)
- Lint / format: `make lint` / `make format` (ruff), `make typecheck` (mypy)
- Build: `make docker-build`

## Project structure
- `config/`: settings (`base.py`, `local.py`, `production.py`), root URLs, Celery, WSGI/ASGI
- `apps/core/`: shared base model (UUID, timestamps, soft delete), pagination, permissions, throttling, exception handler, request logging, health checks
- `apps/accounts/`: custom email-based `User`, JWT auth endpoints
- `apps/tenants/`: businesses, memberships, roles, invitations
- `apps/channels/`: channel accounts of each business (a link to the `wanps-core` account) and the Meta Apps they connect to
- `apps/conversations/`: the inbox, one per channel, read through `wanps.inbox`
- `apps/devtools/`: development only (listed in the local settings, never in production): the `seed_demo` command and the fake Meta (`META_FAKE=true`)
- `apps/crm/`: the contacts of each business, one per chat, created by themselves from the first message of the chat: their list, file and edit, the stages of the pipeline, the internal notes, the tags and the person in charge of each contact, searching and filtering the list, and merging two contacts
- `apps/appointments/`: the appointments of a contact (set up for a contact of the business, listed by contact, moved and cancelled; a cancelled one stays, with `cancelled_at`, and cannot be changed again); they are worked under `/api/v1/crm/contacts/<id>/appointments/`. The agenda of the business is `GET /api/v1/crm/appointments/?from=&to=` (every appointment that overlaps that time, the cancelled ones too, each with its contact; at most 31 days, no pages). The moments sent to these endpoints must say their time zone (`MomentField`); one without it is rejected. Each business's working hours and appointment length are `GET`/`PUT /api/v1/crm/appointments/settings/` (any member reads, an admin replaces them all; hours as `HH:MM` in `BUSINESS_TIME_ZONE`, and `24:00` as the end of a day). They do not limit what members book: they are for the free hours and the assistant. The Google Calendar of the business (`wanps.calendar`, linked by `BusinessCalendar`) is `GET /api/v1/crm/appointments/calendar/` (any member) and an admin connects it with `.../google/start/` (gives the Google URL) and `.../google/finish/` (the `state` and `code` or `error` Google added to `FRONTEND_URL/calendar/google/callback`; an attempt lasts 10 minutes). Each appointment shows as an event in that calendar (the name of the contact and the note): saving an appointment queues `send_to_google` (`apps/appointments/tasks.py`) once the transaction commits, and the job creates, changes or, if it is cancelled, deletes the event from what is saved when it runs. It runs one at a time for each appointment (an advisory lock, so editing waits for nobody) and tries again later if Google does not answer; the appointment keeps `google_event_id` and `google_account`. Anything that writes appointments without `save` (as `merge_contacts` does) sends nothing. The free hours are `GET /api/v1/crm/appointments/free-hours/?from=&to=` (any member; same range rules as the agenda): the slots of one appointment length, from the start of each working range, that start in the future and overlap no active appointment and no busy time of the Google Calendar (`apps/appointments/free_hours.py`); if Google cannot be asked it answers with the appointments only and `google_failed: true`. They only inform: booking is never refused for a busy time. An admin disconnects the calendar with `DELETE .../calendar/`: it withdraws the permission in Google (if Google fails it is only logged) and deletes the `CalendarConnection` for good, which takes the link with it (the soft delete of `BusinessCalendar` would keep the key and the place of the business); the events already in Google stay there. Google withdraws all that an account gave this system, so the permission is only withdrawn when no other connection (of any business) has that email; changing to another account withdraws the previous one by the same rule. Connecting and disconnecting take the lock of the business, and Google is asked after it is released
- Planned apps (not created yet): notifications. Details in `docs/architecture.md`.

## Business rules
Summary of the most critical ones (full detail in the imported file below):
- Everything is scoped to a tenant; no query, handler or reply may cross tenants.
- The frontend never calls Meta; every action goes through this backend's API. `wanps.inbox` is installed and its logic is served by this backend.
- The inbox is one per channel under `/api/v1/inbox/<channel>/`; it reads through `wanps.inbox.services` with a `TenantInbox` limited to the active business's connected accounts, and `wanps.inbox`'s own keyed API is never mounted.
- On Messenger and Instagram, a person can reply 24 hours to 7 days after the client's last message by sending `human_agent: true` in the send action; it is rejected on WhatsApp.
- Initial roles: agent, supervisor, admin.
- Appointments belong to a contact; contacts live in a pipeline.
- Channel secrets are stored encrypted and never returned by the API.

## Conventions
- Code, identifiers, docs and commit messages in English.
- API is versioned under `/api/v1/`; errors use the custom exception handler's JSON format.
- New apps go under `apps/` and follow the layout of `apps/accounts/` (models, serializers, views, urls, admin, tests).
- Emails are stored in lowercase, login ignores capitalization, and the database rejects two users whose emails differ only by case.
- Password links use Django's token generator; their lifetime comes from `PASSWORD_RESET_TIMEOUT` in `.env` and emails link to `FRONTEND_URL`. Outgoing email uses the SMTP settings from `.env`; local defaults to the console.
- The active business comes from the `X-Tenant-ID` header; views opt in with `HasActiveTenant` (`apps/tenants/permissions.py`), which sets `request.tenant` and `request.membership`.
- Invitation expiry comes from `INVITATION_TIMEOUT` in `.env`; a view that needs an admin of the active business adds `IsTenantAdmin` after `HasActiveTenant`.
- The refresh token travels only in the httpOnly cookie `refresh_token` (`SameSite=Strict`, path `/api/v1/accounts/`, `Secure` from `AUTH_REFRESH_COOKIE_SECURE`), never in a body; refresh and logout require the `X-Requested-With` header, and the access token goes in the `Authorization` header. Tokens carry a claim from the password hash (`CHECK_REVOKE_TOKEN`), so any password change cuts every session at once; change-password gives the current device a new pair. Login is limited to 5 attempts per minute per client; set `NUM_PROXIES` to the proxies in front of the API so clients are told apart (never leave it unset: the `X-Forwarded-For` header would be trusted). A daily Celery Beat job deletes the expired refresh tokens. Login takes an optional `remember_me`: without it the cookie lasts until the browser closes, with it 7 days (the choice is a claim of the refresh token, so every rotation and change-password keeps it). `POST /api/v1/accounts/token/logout-all/` (access token) revokes every refresh token of the user and deletes this device's cookie.
- The files clients send are saved the first time someone opens them, through Django's default storage (`MESSAGE_FILE_MAX_BYTES`, `MESSAGE_FILE_RETENTION_DAYS`); a daily Celery Beat job deletes the old ones, so every service that saves or deletes them needs the `media_files` volume.
- The inbox in real time: a member asks `POST /api/v1/inbox/ws-ticket/` (a single-use permit, 30 seconds) and opens `/ws/inbox/?ticket=...`; events (`message.created`, `message.status`, `bot.changed`, `block.changed`, `limit.changed`, `daily_limit.reached`, `failure.changed`, `handover.changed`) are sent from `apps/conversations/events.py` through the channel layer (Redis) to the group of the business. A pause or a block that ends because its time passes sends no event: the source of truth is `bot_paused_until`, `bot_blocked_until` and `bot_limited_until` in the chat, and the frontend compares them with the clock and refetches when it reconnects. `bot_failed_at` (the AI failed to answer) is always cleared by the server, so it always sends `failure.changed`. Likewise `waiting_for_person_since` (the bot asked for a person) is cleared when a person replies or touches the bot of the chat, and always sends `handover.changed`. The server is Uvicorn under Gunicorn (`make run` uses `uvicorn ... --reload`), and the proxy must pass the `Upgrade` headers on `/ws/`. The connection only opens from the origins CORS allows (`CORS_ALLOWED_ORIGINS`, read on every connection; development allows all), and one without an `Origin` header is refused (`config/asgi.py`).
- The AI usage of each business is kept per day, model and payer (platform or own key) in `AIUsage` (`apps/channels/usage.py`), with no prices; the Social Bot team reads it in the Django admin.
- The Social Bot team suspends and reactivates a business with the actions of the Django admin (`suspended_at`): working in it answers 403 with the code `business_suspended`, its invitations are refused, its WebSockets are closed with the code 4403, and its bot does not answer; the profile still lists it with `suspended: true`.
- A business admin sets up the Meta App of the business with `/api/v1/channels/meta-app/` (the app secret and the verify token are write-only; the answer gives the webhook URL to paste in Meta). The app shared by every business is still marked in the Django admin.
- A contact's name written by the team is `custom_name` in the API (`Contact.name`); `name` is only for display (the team's, else the channel's), so edit forms are filled from `custom_name`.
- The person in charge of a contact (`assigned_to`) is a membership of the business, set with the contact edit (the `id` of the list of members); a member who leaves the business shows as nobody in charge, and the assignment comes back if that membership is restored.
- Merging two contacts (`merge_contacts`, `apps/crm/models.py`) deletes the one that goes and sets its `merged_into`: that row keeps the identity of its chat, so a new message of the chat finds it (`message_saved`) and the inbox follows `merged_into` to the contact that stays (`contact_of_chat`). A contact's chats are itself plus the contacts merged into it, and a merge re-points the ones already merged so it is always one step. A merge also takes the lock of the business that the changes to the stages take first, so the two never run at once. Anything that looks a contact up by its chat must also look at the deleted ones and follow `merged_into`. The contact list takes `last_contact_at` and the search from the contact's own chat and from the chats of the contacts merged into it; the name shown is still the one of the contact that stays.
- Every write on a contact, or on what hangs from it, takes `lock_contact` (`apps/crm/models.py`) inside its transaction before writing, so a merge cannot lose it; the stage is locked first when both are needed. Races are tested with `at_the_same_time` (`apps/crm/tests/test_races.py`).
- Anything that hangs from a contact must move to the kept contact in `merge_contacts`, and be deleted before the contacts in `seed_demo --reset`.
- Every business gets the default pipeline stages when it is created (`apps/crm/signals.py`), and every contact always has a stage: anything that creates contacts in bulk must set it.
- Every change to the stages of a business takes `lock_stages_of` (`apps/crm/views.py`), and anything that puts a contact in a stage calls `stage_was_deleted` (`apps/crm/models.py`) in the same transaction, before saving a contact that already exists (except the `seed_demo` command, which only runs in development).
- Deploy with the web, Celery worker and Celery beat services stopped while `migrate` runs: a data step followed by a `NOT NULL` (as in `crm` 0006 and 0007) fails if old code writes rows in between.
- Per-area rules live in `.claude/rules/`.

## Detailed documentation
@docs/architecture.md
@docs/business-rules.md
