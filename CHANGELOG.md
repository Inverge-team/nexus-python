# Changelog

All notable changes to `inverge-nexus` are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/) and the project uses
[semantic versioning](https://semver.org/).

## [1.13.0] — 2026-12-19
### Added — Live Chat
- `client.live_chat` (sync and asyncio): `user_hash` / `identity` for signed-in
  users, `widget_script` (the website widget's embed code, every value
  escaped), and — with an API key granted Live Chat server access — `session`,
  `create_thread` / `direct`, `thread`, `events`, `add_member` /
  `remove_member`, `post` (retry-safe client id), `logout`, `erase`.
  `NEXUS_LIVE_CHAT_IDENTITY_SECRET` / `NEXUS_LIVE_CHAT_SERVER_KEY`, or
  `client.live_chat.using(identity_secret=…, server_key=…)`.
- `nexus.resources.live_chat.verify_webhook` (signature, 5-minute window,
  replay check).
- Django: `{% load nexus_live_chat %}{% nexus_live_chat %}` (signed in as
  `request.user`; `NEXUS["LIVE_CHAT_*"]` settings) and the `@live_chat_webhook`
  view decorator. Flask: `{{ nexus_live_chat() }}` and
  `@nexus_ext.live_chat_webhook`. FastAPI: the `live_chat_webhook(secret)`
  dependency.
- `NEXUS_LIVE_CHAT_ENABLED` switch.

## [1.12.0] — 2026-11-23

### Added — Messaging forwards your end user's IP
- `verifications.start()` and `send(message_class="otp")` send the request's
  client IP as `X-Client-IP`, for the per-IP rate limit. The Django / Flask /
  ASGI / WSGI middleware binds it from the address the framework resolved
  (never a raw `X-Forwarded-For`); Celery tasks carry it from the request that
  queued them (`propagate_client_ip()`, also run by `install_celery`). Other
  queues: `nexus.client_ip.current_client_ip()` + `with client_ip(ip):`.
- `verifications.start(..., client_ip=...)` overrides it.
  `NEXUS_FORWARD_CLIENT_IP=false` or `set_forwarding(False)` turns it off.
  Private and proxy addresses are never sent.

## [1.11.0] — 2026-11-22

### Changed — Live Activities are delivered asynchronously
- `start` / `start_template` / `update` / `update_data` / `end` (and the
  builder's) are accepted at once (HTTP 202) and Nexus delivers them in the
  background — per-push timeouts, retries, strict order per activity — so a
  call never waits on Apple or Google and no longer times out when they're
  slow. They now return `{accepted, jobId, activityId, status}` instead of the
  device counts.

### Added
- `live_activities.job(job_id)` (sync + async): the outcome of a queued call —
  `status`, `attempts`, `result` (`{ios, android, …}`), `lastError`.

### Fixed
- A repeated start for an activity a user already has now updates it instead
  of starting a second one, so retrying a start is safe.

## [1.10.0] — 2026-11-22

### Added
- **Billing suspension stops all calls.** After one `402 billing_suspended` the
  SDK sends nothing for the pause the API asks for (`details.retryAfterSeconds`,
  default 5 minutes), across every client in the process: telemetry is dropped,
  other calls raise the new `BillingSuspendedError` (`local=True`) without a
  request. When the pause ends one probe goes out; a refusal starts a new pause,
  success resumes. Messaging is never paused; `402 insufficient_balance` is not a
  suspension.
- `nexus.exceptions.is_delivery_failure(exc)`.

### Fixed
- **No more report loops.** The Celery delivery task never fails (it drops 4xx
  and suspensions, retries only outages, then drops), and `task_failure` /
  `capture_exception` never report the SDK's own failure to reach Nexus — a
  failed delivery used to be reported through another delivery, endlessly.

## [1.8.0] — 2026-11-06

### Added
- **Scheduled push**: `send_at(at)` on the push builder (an aware `datetime`, epoch
  seconds or an ISO-8601 string with an offset; naive times are refused),
  `schedule(at)`, `name(label)`, and `client.push.schedule(ids, at, …)`.
  `client.push.scheduled(id)` / `cancel_scheduled(id)` (sync and async).
- **`when()` / `unless()`** on the push builder (Laravel-style); callbacks take
  `(builder)` or `(builder, value)`, a callable value is evaluated lazily.
- **Per-language push**: `title()` / `body()` (and `push.send(title=…, body=…)`)
  take `{"en": "…", "ar": "…"}`; each device gets its language's, empty
  translations fall back to the default language, set with
  `default_language(lang)` (else `en`, else the first given).

### Changed
- `image(None)` / `body(None)` leave the field unset, and empty ids in
  `to_users()` / `to_segments()` are ignored.

## [1.7.1] — 2026-11-04

### Added
- `messaging.verifications.start(..., channels=[...], whatsapp_template=, whatsapp_language=)`:
  codes now go out on the cheaper of WhatsApp and Telegram for the number first (the API's
  new default);
  `channels` sets the order.

## [1.7.0] — 2026-11-04

### Added
- **Messaging** — send on WhatsApp, Telegram, SMS and the other channels from
  your backend. `client.messaging.send(channel, to, body=… | template=… |
  content=…)`, `get()`, `events()`, `upload_media()` (WhatsApp) and
  `upload_telegram_file()`; OTP codes over Telegram with SMS fallback via
  `client.messaging.verifications.start/check/get/cancel`. Same API on
  `AsyncNexusClient` with `await`.
  - Every send carries an `Idempotency-Key` (generated, or `idempotency_key=`),
    so it is retried safely; verification start/check are never retried.
  - Messaging always runs directly, even on a `background()` client (the
    caller needs the message id, and a queue can't carry an upload), and
    raises even with `silent=True` — a failed send must not look sent.
  - New switch: `NEXUS_MESSAGING_ENABLED` / `services={"messaging": False}`.

### Fixed
- A `with_dispatcher()` / `background()` sibling now shares the parent's
  transport instead of building its own.

## [1.6.0] — 2026-10-28

### Added
- **Nexus DocStore** — the document database. `client.docstore()` (service key
  from `NEXUS_DOCSTORE_SERVICE_KEY` or `service_key=`, rules bypassed) and
  `.as_user(jwt)` (security rules apply as that end user); same API on
  `AsyncNexusClient.docstore()` with `await`.
  - Refs and queries: `collection().doc().get/set/update/delete`, `add()`,
    `where(field, op, value)`, `or_/and_/not_/where_related`, `order_by`,
    `limit`, keyset `start_after`, `select`, `expand`, `search`, `as_of`,
    `with_count`, `stream()`, `count()`, `aggregate(..., group_by=)`.
  - Field values (`nexus.docstore`): `increment`, `multiply`, `minimum`,
    `maximum`, `array_union`, `array_remove`, `array_push(keep_last=)`,
    `server_timestamp`, `delete_field`, `merge_field`.
  - `batch()` (also a context manager), `run_transaction(fn)` (optimistic,
    retried on a race), `if_version` preconditions, `history()`, `restore()`,
    whole-collection `restore(as_of, dry_run=)`.
  - `changes()` / `watch_changes(since=)` — resumable change stream (CDC).
  - `deploy_collection(name, config)` / `list_collections()` — collections as code.
  - `verify_webhook(body, headers, secret)` for DocStore trigger webhooks.
  - New `ConflictError` (409, `is_precondition_failed`) and
    `ServiceDisabledError`. DocStore calls always raise (also with
    `silent=True`) and always run synchronously, even with a background
    dispatcher. `NEXUS_DOCSTORE_ENABLED=false` makes them raise
    `ServiceDisabledError` without a request.

### Changed
- A `429` whose error code is `usage_limit_exceeded` (a usage limit set in the
  console was reached) is raised at once instead of retried — waiting cannot
  lift it before next month. Other `429`s still back off and retry.

## [1.5.0] — 2026-10-27

- **Telescope: ignore response statuses.** `telescope.init(ignore_statuses=["200",
  "3xx", "401-403"])` (or `NEXUS_TELESCOPE_IGNORE_STATUSES=200,304`, or
  `TELESCOPE={"ignore_statuses": [...]}` in Django settings): a request answered
  with a matching status is never sent, together with every entry it recorded.
  Merged with the list set in the console (Telescope → Settings), which the SDK
  now also applies before sending. `recorder.ignores_status(s)`.

## [1.4.0] — 2026-10-27

- **Nexus Shield** — verify that a request really comes from your app on a real
  device. `client.shield.verify_request(headers=…, method=…, url=…, body=…,
  resource="checkout")` reads the `X-Nexus-Shield` + `DPoP` headers your app
  sent, binds the raw body, and returns a `ShieldVerdict` (`allowed`, `reason`,
  `score`, `level`, `providers`, `device_id`, …). Replay protection, blocked
  devices and the resource's console policy are applied by Nexus. Also
  `client.shield.verify(token, proof, method, url, …)` and the async twins.
  Never retried (a retry would see its own proof as replayed). New switch
  `NEXUS_SHIELD_ENABLED`.

## [1.3.0] — 2026-10-25

### Added

- **Nexus Telescope** — `nexus.telescope` records request journeys: Django
  (`DjangoTelescopeMiddleware`: ORM queries, model saves/deletes), FastAPI /
  Starlette and any ASGI app (`TelescopeASGIMiddleware`), Flask
  (`instrument_flask`) and any WSGI app, Celery tasks as jobs that join the
  dispatching trace, plus `requests` / `httpx` (W3C `traceparent` propagated),
  SQLAlchemy, redis-py and the `logging` module. Spans (`with telescope.span()`,
  `@telescope.traced()`), jobs/commands/schedules, tail sampling and console
  settings. Context on `contextvars` (per thread and per asyncio task); delivery
  on a fork-safe background thread whose `flush()` waits for in-flight batches.
  Switch off with `NEXUS_TELESCOPE_ENABLED=false`.

## [1.2.0] — 2026-10-21

### Added

- **Switch services off without removing code** — `NEXUS_<SERVICE>_ENABLED=false`
  (and `NEXUS_ENABLED=false` for all) or `services={...}` / `enabled=False` in
  code; off wins. A switched-off service makes no request and never raises (even
  without `silent`), events/logs aren't buffered, the realtime socket doesn't
  connect. `client.enabled(service)`.

## [1.1.0] — 2026-10-21

### Added

- **Live Activity templates.** `client.live_activities.template(key, activity_id)`
  starts an activity from a template designed in the Nexus console (or an inline
  design) and sends only data; the mobile SDKs render it on iOS + Android in each
  device's language. New builder setters `step`, `eta_at`, `eta`, `value`/`values`,
  `canceled`, `done`, `data`, plus `lang` / `alert` for the start. Updates and ends
  send partial `data` the server merges. Plain forms `start_template`,
  `update_data`, `end(..., data=...)` — sync and async.

### Unchanged

- The plain `activity(type, id)` contentState path; `progress()` / texts on their
  own still send `contentState`.

## [1.0.0] — 2026-10-04

First release. Full coverage of the Nexus partner API from Python.

### Added

- **Clients** — `NexusClient` (sync) and `nexus.aio.AsyncNexusClient` (asyncio),
  sharing one definition of every endpoint, so the two can't drift apart.
- **Products** — sessions, events, logs, errors, feature flags, Remote Config,
  realtime rooms, deep links, surveys, push, in-app messages, Live Activities,
  session replay, and Voice (sessions/legs/IVR/transfer/conference/presence/
  quality/recordings).
- **Module-level default client** — `nexus.init()`, `nexus.track()`,
  `nexus.identify()`, `nexus.events.…`, for scripts and workers.
- **Ambient context** — `nexus.context` on `contextvars`, correct per thread and
  per asyncio task; identity flows into every capture without being passed down.
- **Buffered ingest** — events and logs batch on a background thread, grouped by
  identity, with a bounded queue, interval/size triggers, `atexit` flush and
  post-`fork()` recovery for prefork servers.
- **Integrations** — Django (app + middleware + settings + `manage.py
  nexus_test`), Flask (extension), FastAPI/Starlette (middleware, dependency,
  lifespan), Celery (signals + a queued dispatcher), plus generic WSGI and ASGI
  middleware for every other framework.
- **`NexusLogHandler`** — forwards `logging` records to Nexus logs and sends
  records with `exc_info` to error monitoring too. Safe on the root logger: it
  drops the SDK's own diagnostics *and* anything logged during a Nexus delivery,
  so `httpx`'s per-request INFO line can't feed the handler its own traffic.
- **`RealtimeSocket`** — listen to realtime rooms via `python-socketio`
  (optional extra).
- **Config layering** — explicit arguments sit on top of the `NEXUS_*`
  environment, so `NEXUS_BASE_URL` repoints a deploy whose key lives in code.
- **Graceful flags** — `is_enabled` / `variant` / `payload` log and fall back to
  the caller's default when evaluation fails; `evaluate()` still raises.
- **Transports** — stdlib `urllib` by default (zero dependencies), with
  `requests` / `httpx` picked up automatically when installed; `httpx` /
  `aiohttp` / thread-pool for async. All swappable.
- **Typed errors** — `ApiError` and friends carrying status, code and details;
  `silent=True` for telemetry that can never raise.
- **Retries** — exponential backoff with jitter and `Retry-After`, applied only
  to requests that are safe to repeat.
- **Fluent builders** — `push.notification()` and `live_activities.activity()`,
  shared between the sync and async clients.
- Typed throughout (`py.typed`); Python 3.8+.
