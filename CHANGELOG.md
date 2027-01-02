# Changelog

All notable changes to this project are documented in this file.
Format based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
versioning follows [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [2.5.0] - 2026-12-31

### Added
- **SF-608 — detector metrics.** The detector serves Prometheus metrics (`--metrics-port`, `9100` in compose, not published): transactions, alerts by type, errors, processing time and which components were ready at startup. New alert rules: `DetectorDown`, `DetectorErrors`, `DetectorComponentMissing`, `DetectorSlow`. New dependency: `prometheus-client`.
- **SF-607 — schema upgrades.** The API, the detector and the seed scripts bring the database to the newest Alembic migration before they use it, in one transaction and one process at a time. A database that v2.4 or older created without a version is compared with migration `002` (columns, primary keys, unique, foreign key and `NOT NULL` rules), marked and upgraded with its rows kept. Migration `003` makes the 63 columns `NOT NULL` that the models require and the earlier migrations left nullable. If the schema cannot be upgraded, they stop with `SchemaError` instead of running on it. The migrations moved from `alembic/` into the package, so the Docker image contains them; `python -m sentinelflow.database.migrate` runs them by hand.
- **SF-604 — user administration.** Admins list, create, close and reopen accounts, change roles and reset passwords on the new `/users` page and through `/api/v1/users`. The last active admin cannot be closed or demoted (`409 last_admin`). Closing an account ends its sessions; resetting a password revokes its refresh tokens. No migration is needed.
- **SF-602 — detector as a compose service, its alerts on the live stream.** `docker compose --profile detector up -d` starts the Kafka detector (and `kafka-init`, which creates the `transactions` and `alerts` topics); the Tailscale demo stack always runs it. The API reads the `alerts` topic and broadcasts the stored alert on `/ws/alerts`, each `alert_id` once. The API still starts without Kafka and connects when it appears; an empty `KAFKA_BOOTSTRAP_SERVERS` turns this off.
- **SF-605 — the account history survives a restart.** Ingested transactions (`POST /transactions` and the detector) are stored in the existing `transactions_summary` table, and the API and the detector rebuild the model's account history from it at startup, so a restart no longer changes the scores. A transaction that could not be stored is tried again when it is resent and with the next ones. Scoring, saving and every route that queries the database no longer run in the event loop, and database connections and statements have a time limit, so an unresponsive database does not stop `/system/health`. Text with a NUL character gets `422`. No migration is needed. `risk/score` still writes nothing. Details: ADR 0003 §4.
- **SF-603 — performance benchmark.** `scripts/benchmark.py` measures `POST /transactions` and the Kafka → detector → alert path (p50/p95/p99, throughput, failed requests and lost alerts) and writes a report with hardware and commit to `reports/performance/`. `deploy/bench/compose.bench.yml` runs the stack on separate volumes so development and demo data are not touched. Commands and first results: `docs/PERFORMANCE.md`.
- **#121 — cleanup of the transaction history.** `python -m sentinelflow.repository.purge_history` deletes the rows of `transactions_summary` that a restart no longer reads and that were stored at least 90 days ago (`--keep-days`, `--dry-run`). It runs next to the services and does not change the feature vectors. A weekly systemd timer is included but not enabled.
- **SF-610 — acceptance test for v2.5.0.** `docs/SPRINT6_DEMO.md` lists the gates with the results of a local rehearsal, and `scripts/acceptance_check.py` tries the ones that are hard to try by hand (live stream without a token, simultaneous logins, login limit). The rehearsal showed that more than 10 people who sign in at the same moment behind one address need a higher `SENTINELFLOW_RATE_LIMIT_LOGIN_FAILURES`; the demo guide says so.
- **The alert and case lists can be downloaded as CSV** by analysts and admins, with the chosen filters and up to the newest 5,000 rows. The file opens in a Turkish Excel; text that Excel would run as a formula is made harmless.
- **An alert can be dismissed with a reason.** The alerts page also shows who dismissed an alert, when and why. The reason belongs in the body of `POST /alerts/{id}/dismiss`; the query parameter `reason`, which ends up in logs, is deprecated.
- **The alert list can be filtered by open and dismissed alerts,** also in the CSV download.
- **Alerts can be searched** by a whole alert id, transaction id or IBAN, on the alerts page and with the new `search` parameter of `GET /alerts`.
- **An alert links to the network of its two accounts** on the graph page (`/graph?iban=…`), and so does an account that is selected in the graph.
- **The alerts of the dashboard open with their details** (`/alerts?alert=<id>`), and so does the alert that the demo form raised.
- **The case page shows the details of its alerts:** both parties, time, description and model score. Alerts after the first 20 can be loaded too; they were never visible.
- **The cases can be filtered by open and by assigned to me,** also in the CSV download.
- **The graph page lists the payments of an account** with the model score, also without Neo4j (`GET /transactions?iban=…`).

### Changed
- **The CI type check is blocking.** `mypy` reported 110 errors that nobody saw because the step could not fail. They are fixed; unused async methods of `AlertRepository` were removed.
- **The unused async database layer is gone,** and with it the dependency `asyncpg`.

### Fixed
- **The help assistant described a system that does not exist:** three models (IsolationForest, XGBoost, AutoEncoder) instead of the one LightGBM model, checks that no rule makes, and an outdated MASAK amount. Its answers now match the detectors and include the keyword alert. It also answers every question it suggests, and a word such as "tarihi" is no longer taken for the greeting "hi".
- **Ordinary company names raised keyword alerts.** Every "Anonim Şirketi" (joint-stock company) matched the keyword "anonim" and "gizlilik sözleşmesi" matched "gizli". They no longer do, and "acil" is not found inside names such as "Hacılar".
- **Turkish capitals passed the text rules.** "KRİPTO", "GİZLİ" or "ACİL" in a description raised no `blacklist_keyword` alert, "İSTANBUL" was an unknown city for the travel check, and PEP and sanctions screening did not find "AHMET POLİTİKACI" for the listed "Ahmet Politikacı". Text is now compared without case and Turkish letters (`sentinelflow/text.py`), also in the customer risk score and the chat assistant.
- **A transaction with `description: null` lost the alerts of the other detector engines.** It is checked like an empty description now.
- **Screening match ids changed at every start.** `match_id` is now derived from the list entry (`PEP-` or `SAN-` and 12 characters).
- **Detector alerts lost the currency and the cities.** An alert for 5,000 USD was stored and listed as 5,000 TRY without cities. Currency, both cities and what the rule found (ring path, distance, keywords, as `evidence`) are now stored and sent to Kafka. Alerts that are already stored do not change.
- **The ring list could run for minutes and load the database that the detector uses.** With 1,000 accounts and 8,000 transactions it took 46 seconds, and nothing stopped it. Neo4j now stops a graph query after 10 seconds (the detector's ring check after 5), the API answers `504`, and the graph page still shows the network. The list covers the last 7 days and rings of up to 5 transfers, like the detector; `hours` and `max_depth` change that.
- **False money ring alerts.** Two accounts that paid each other twice were reported as a critical ring, and after a real ring every later payment of its members raised a new alert. A ring now needs different accounts, and only the transaction that closes it raises an alert. Repeated payments between the same accounts are one ring.
- **The ring list showed the accounts in the wrong order,** sorted by IBAN instead of along the money, and under another id than the alert. Both now name a ring alike; ids differ from the ones shown before.
- **A transaction that Kafka delivered twice was stored twice in the graph.** New transactions are stored once. One without a name or amount no longer stops the ring check.
- **The graph API invented data when Neo4j was missing or a query failed:** random accounts and random "critical" money rings, the rings without any mark. `/graph/data` and `/graph/rings` now answer 503 like `/graph/account`, and the web page says that Neo4j is not running.
- **Different accounts of the same bank could appear as one node,** because the graph API cut account numbers to 12 characters. It returns the full number now.
- **A slow graph query stopped the whole API** until it finished. Graph queries run in the thread pool now.
- **A case added up different currencies and called the sum TRY.** Cases have a new field `amounts_by_currency`, and the web shows each currency separately. `total_amount` stays as it was, but a transaction with several alerts counts once in both.
- **Several settings in `.env.example` did nothing.** The ring length, the Kafka topics of the detector, `REDIS_DB`, `GENERATOR_*` and, for the API, `LOG_LEVEL` now take effect. The default longest ring is 5 transfers, which is what the detector used; an `.env` copied earlier still says 6 and now gets 6. Settings without any use are gone: `KAFKA_CONSUMER_GROUP`, `TRANSACTION_TIME_WINDOW_MINUTES`, `DEBUG`, `ML_MODELS_PATH`, `ML_ENSEMBLE_THRESHOLD`.
- **The README and the landing page described things the code does not do:** an async database stack, scikit-learn keyword rules, the real sanction lists, alert examples that no engine produces. They now match the code; the setup steps on the landing page include the `.env` file and the first admin.
- **The Streamlit panel showed invented data and no real alerts.** It started with five made-up alerts, made up the number of scanned transactions and always called Neo4j and Redis online, while it reconnected to Kafka every two seconds and so received nothing. It now shows the alerts of the Kafka topic, also those of the fraud model, in their own currency. Sample alerts appear only on request, marked DEMO.
- **The travel check stopped for an account, or raised a false alert, depending on how a time was written.** After a time without an offset, every later transaction of that account failed with an error that only the log showed. A time with a space instead of `T` was read as "now". Times without an offset are UTC now, like for the fraud model. A transaction that Kafka delivers late or twice is compared with the real time between the two and no longer replaces a newer location. Account numbers are no longer added to a Redis set that nothing read and that never expired (`sentinelflow:geo:users`; an existing one can be deleted).
- **Detector alerts were lost while the database did not answer.** The detector keeps the transaction in Kafka and reads no more until its alerts are stored; only then are they published, so the live stream finds them. A detector that is killed meanwhile reads the transaction again (`sentinelflow_detector_alerts_waiting`), also one of a new consumer group, and the fraud model raises its alert again: the account history is stored after the alerts.
- **`POST /transactions` lost an alert while the database did not answer,** but said "fraud detected" with `200`. It answers `503 alert_not_stored` with `Retry-After` now; the alert is stored when the sender sends the transaction again. Of two requests with the same transaction only the one that stored the alert counts and broadcasts it.
- **A transaction that reached the API and the detector at the same time got two alerts,** and failed with an error when it came again. The second writer waits for the first and takes its alert.
- **A name in a transaction could hide alerts.** Square brackets such as `[/b]` stopped the detector from publishing the remaining alerts of that transaction, and an alert with a name longer than 200 characters was never stored. Such text is now printed as it is and cut to its column.
- **One client that stopped reading held up the live stream for everyone.** Alerts went to the connected browsers one after the other without a time limit, and `POST /transactions` waited for them too. They are sent in parallel now, and a client that does not take an alert within 5 seconds is disconnected; the web page connects again by itself.
- **The alerts page ran in a loop after 20 live alerts.** It added the same alerts again and again, and the total kept rising. Live alerts also ignored the chosen filters, and alerts raised while the connection was down did not appear until a reload. The page now counts each alert once, applies the filters and loads the list again after a reconnect.
- **A filter chosen on a later page of the alerts or cases showed "not found".** The page number stayed; the list now starts at its first page.
- **One alert with an unknown currency code such as `$` broke the dashboard for everyone.** Its amount is shown with the code as it is.
- **Two open tabs signed the user out.** When the access token expired, both tabs used the same single-use refresh token; the one that came second ended the session for both. Now one tab refreshes and the others use its tokens.
- **Signing out in the web did not end the session.** Only the browser forgot it; its refresh token still worked for up to 7 days. The web now ends it on the server as well. `POST /auth/logout` takes the refresh token in the body and then needs no access token; in the URL, where it ends up in logs, it is deprecated. Other devices of the same account stay signed in.
- **A tab kept the account it was opened with.** After a sign-out and another sign-in in a second tab, it still showed the first account, while its requests were sent in the name of the second. Every tab follows now.
- **The amounts of a money ring were added together whatever their currency,** and shown without a unit. The graph stores the currency now; the API has `amounts_by_currency` for rings and accounts. A ring is critical above a limit of its own currencies, about 100,000 TRY, and not above 100,000 of anything. Payments stored before count as TRY.
- **A page of alerts or cases could repeat or skip a row** when several had the same time, also in the CSV download.
- **KYC scored a customer without an occupation, or with one like "a", as a politician.** Occupations are compared word by word now.
- **KYC reported every "Lütfi" as sanctioned,** because the alias "TF" is a part of the name. Names are compared word by word now, whatever punctuation or invisible characters are inside; a name without letters gets 422.
- **Dismissing an alert again replaced who dismissed it, when and why.** The first dismissal stays.
- **The API never returned who dismissed an alert, when and why.** The three fields were stored, but the answer was always `null`.
- **The case list could show the cases of the previous filter** when its answer came late, and the refresh button did not update the counters.
- **The graph and the screening page could show the result of an earlier account or person** when its answer came late. The account search takes an IBAN in groups of four now.
- **`scripts/replay_transactions.py` counted a refused transaction as successful.** It names the reasons now, waits for a busy API, makes valid IBANs and ends with exit code 1 when a transaction was not accepted.
- **The sign-in page showed the English messages of the API.** They are in Turkish now.
- **The main fraud type of a case was chosen at random** when its alerts had several types, and the one sent by the analyst was dropped. It is the type with the most alerts now, or the analyst's choice.
- **The API key of transaction ingestion** is compared in constant time.
- **Prometheus never read the API's metrics.** `/metrics` returned the text as one JSON string; it is plain text now. The alert rules were not mounted into the Prometheus container, so none was ever loaded. `HighErrorRate` compared errors per second with a limit meant per minute.
- **A Redis outage looked like a quiet detector.** Failed location reads were logged and treated as "no earlier location"; they now count as detector errors, and so do transactions that could not be stored for the account history.
- **People who sign in together are no longer refused.** A login held one of the 10 places of its address until its password was checked, so with 15 correct logins at the same moment 5 got `429` and "60 seconds". They now wait for the ones before them. Failed logins are limited as before, parallel ones too.
- **Only 15 provinces were known to the travel check;** a payment from any other was not checked. It knows all 81 and 21 foreign cities now. Cities that are less than 150 km apart (`IMPOSSIBLE_TRAVEL_MIN_DISTANCE_KM`) raise no alert any more: only the centre of a city is known, and the border of two provinces is crossed within minutes.
- **The graph page read every payment ever made** to show the last 24 hours. Neo4j finds them by their time now. A payment without names no longer replaces the known names of an account by "Unknown".
- **A case could be assigned to a name that does not exist.** Only active analysts and admins are accepted (`422 unknown_assignee`), and the web offers them in a list (`GET /cases/assignees`).
- **The graph marked the payments that the generator had labelled, not the ones with an alert,** so in the demo every account was red and a real payment never was. It marks what has an alert that nobody dismissed now, and draws the accounts of the newest alerts first. The ring list shows when a ring was closed, not when the page was opened. The generator also made payments up to two hours in the future, which hid all others.
- **The neighbourhood of an account lacked payments between its outer accounts,** so a ring of five was shown open. Of more than 200 payments the account's own come first now.
- **The dashboard showed 0 transactions while the detector worked,** because it read the counters of the API process. It counts the payments and alerts of the last 24 hours now (`transactions_24h`, `alerts_24h` in `GET /system/stats`), and its texts have their Turkish letters.
- **The first paragraph of the landing page was invisible** on screens wider than 640 pixels.
- **The history of a case was partly in English.**
- **The generator reported success without Kafka.** It now says how many payments were not delivered, also those that never got into the queue, and ends with exit code 1.
- **A failed restore could leave the server without its database.** `pg_restore.sh --replace` restores into a second database and swaps the two when it is complete. It refuses while the detector still writes, and drops only databases that it created itself.
- **The API scored an account as new when its payments had come through Kafka,** until it restarted. Before each score it loads what the detector stored about the two accounts.
- **Severities and alert types had several names in the web,** some of them English. Each has one Turkish name on every page and in the CSV download now. The dashboard shows who is signed in. Amounts have two decimals (`9.985,20 TRY`, not `9.985,2 TRY`), and the score form shows whole IBANs.
- **The Neo4j schema file described a model that is not in use.** It creates the constraint and indexes of the real one now and removes the old ones. Compose no longer downloads the APOC and GDS plugins, which no query called; the volume `sentinelflow-neo4j-plugins` can be deleted.
- **One payment with a date far in the future switched off the history of its accounts.** Everything that came later counted as older and was not seen by the fraud model. A payment more than a day ahead is recorded with the current time now.
- **Some invalid values ended in a `500`:** a NUL character, a huge page number, a UTC offset of 20 hours, a year before 1678, an IBAN that grows over 34 characters in capitals. The answer is `422` now, and `401` for a login.
- **Kafka messages without the optional fields lost their alerts.** Without `transaction_id` only the first alert of a type was stored, and without the id, `timestamp` or `currency` the fraud model did not score the payment. They are filled from the message now. An id of more than 50 characters is shortened with a digest; `POST /transactions` refuses it with `422`.
- **The alert lists showed only the clock,** so an alert of last week looked like one of today. Older alerts have their date now.
- **The descriptions of alerts were in English** on a Turkish page, and so were the pages for an unknown address and for a crash. New alerts are described in Turkish, a money ring with all of its accounts.
- **A short outage of the database or the API signed users out** when their access token expired in it. They stay signed in now, and the page says that the system does not answer at the moment. The API answers `503` (`database_unavailable`) instead of a bare `500`.
- **After a restart of the computer the detector ran without the money ring check,** because Docker starts all containers at once and Neo4j needs longer. With a slow PostgreSQL it stored no alert at all. It waits for them now and keeps trying to reach Neo4j and Redis. One that goes away later shows as `component_up` 0 as well.
- **Neo4j could not start after a crash or a power cut** ("already running"), because its old pid file was still there.
- **An API that started before PostgreSQL stayed degraded** and without the account history until somebody restarted it. It catches up by itself now, and transactions that came in meanwhile are stored.
- **`/system/health` said `healthy` for a database that had gone away** since the API started. It shows the last answer now, at most about 15 seconds old.
- **A detector that was killed raised up to one alert per payment of the same money ring,** because Kafka delivers the last transactions again. Only the payment that closed the ring raises it now.
- **The detector ended with exit code 0 after a fatal error** and said that it stopped gracefully. It is 1 now.
- **After an upgrade the hand-started detector of v2.4.0 could take the payments of the new one.** Both read the same Kafka group. `funnel.ps1` removes the `demo-detector` container before it starts the stack.
- **A copied `.env.example` started PostgreSQL with the password `***`.** The three required secrets are empty now, so that compose names what is missing. The setup steps of the README work as written.
- **The grey text of the web was hard to read** (contrast 2.5 to 3.9, WCAG AA asks for 4.5), and the button that shows the password had no name for screen readers. A browser test scans every page with axe now.
- **Tab left the password dialogs for the page behind,** where Escape did not close them. The focus stays in every dialog until it is closed.

### Removed
- **SF-609 — the unused `mlops/` package.** Nothing in the application imported it (about 4,000 lines); only its own tests did. Its last version is in the `v2.4.0` tag. The model in use is described by its artifact and `docs/ml/README.md`.
- **Account lock after 5 failed logins.** It never took effect: the login route rolled its counter back. A working lock would let anyone who knows a username shut that account, so failed logins are limited per client address instead (SF-606). The columns `failed_login_attempts` and `locked_until` stay, unused; no migration is needed.
- **Unused panel code and scripts:** the Streamlit panel's `components.py` and `i18n.py`, `run_demo.py`, `test_graph_engine.py`, `analyze_coverage.py` and the `faker` dependency. `sentinelflow-generate` makes the demo data.

### Security
- **A user's expired sessions are deleted at the next sign-in.** Their rows kept the IP address and browser of every old session.
- **A wrong password told whether an account exists or is closed,** by the message and by the time of the answer. Both are the same now; only the right password tells that an account is closed.
- **Web dependencies updated.** Next.js 16.1.6 had known holes, among them remote code execution without a login; it is 16.5.3 now. The other packages the web ships are updated too, and CI fails when one of them has a known vulnerability.
- **A password reset also stops a login that is in progress.** A login that overlapped with an admin's password reset kept a valid session, and the user's own password change could overwrite the new password. The account is now locked and checked again after the password check. A token refresh locks the account first too, so it cannot deadlock with a reset.
- **Validation errors no longer repeat the input.** A `422` contained the submitted value, so a password that broke a rule came back in the response. `input` is removed from every `422`.
- **SF-606 — rate limits on login, token refresh and scoring.** Per minute: 10 failed logins and 60 token refreshes per client address, 120 scored transactions per user. Past a limit the API answers `429` with `Retry-After`, and the web says how long to wait without ending the session. Successful logins and the `X-API-Key` path are not limited. The limits are settings (`SENTINELFLOW_RATE_LIMIT_*`, `0` = off). Behind the demo and production proxies the API now sees the visitor's address instead of Caddy's; `X-Forwarded-For` is believed only from `FORWARDED_ALLOW_IPS`.
- **SF-601 — the live alert stream requires a login.** `/ws/alerts` accepted anonymous connections and sent them every alert. A client must now send `{"type": "auth", "token": "<access token>"}` as its first message within 10 seconds; the server closes the connection with `4401` when the token is missing, invalid or expired, or when the account is disabled (checked every minute while connected). The web client renews the token and reconnects. **Other WebSocket clients must send this message too.**

## [2.4.1] - 2026-12-30

### Fixed
- **Different rings could share an id (#110 review).** `ring_id_for` mapped every ring to one of 100,000 ids; it now keeps 12 hex digits of the SHA-1 (`RING-` + 12 characters). Ids stay the same across restarts, but differ from the ones shown by 2.4.0.

### Security
- **`.env` is no longer tracked.** The demo computer's `.env` is removed from the repository; its values remain in the git history and must be rotated. CI fails when any `.env` file other than `.env.example` is tracked, and `AGENTS.md` / `CLAUDE.md` tell coding agents not to commit one.
- **Demo account passwords are no longer in the repository.** `demo-accounts.txt` is removed; the passwords it listed were changed on the demo computer and stay readable only in the git history. `docs/DEMO_TAILSCALE.md` §4 now points to the password vault.
- **CI dependency audit ignores one advisory without a fixed release.** CVE-2026-92786 (`lightgbm`); the reason is in `.github/workflows/ci.yml`. Remove it when a fix is published.

## [2.4.0] - 2026-12-07

### Added
- **Tailscale Funnel demo.** `scripts/funnel.ps1` starts the stack with `deploy/funnel/compose.funnel.yml` (every container port bound to `127.0.0.1`, registration closed, Caddy on `127.0.0.1:8088` routing `/api` and `/ws` to the API and blocking `/metrics`, `/docs` and registration), waits for health, turns Funnel on and prints the address; `-Stop` / `-Down` turn it off.
- **Web same-origin mode.** `NEXT_PUBLIC_API_URL=same-origin` makes the web call `/api` on the page's own host and open the WebSocket from `window.location`, so one bundle works on `localhost` and on the Funnel address.
- **SF-520 — network graph and money rings (#104).** New `/graph` page displaying the Neo4j transaction network, detected money-laundering rings and account neighbourhood exploration.
- **SF-521 — transaction risk scoring tool (#100).** New `/score` page letting analysts score a transaction with the active LightGBM model and inspect the decision threshold and top-5 feature contributions.
- **SF-522 — customer KYC screening (#103).** New `/kyc` page for sanctions and PEP screening via `POST /api/v1/kyc/screen`.
- **SF-523 — synthetic demo transaction form (#101).** Analysts can submit a synthetic demo transaction directly from the dashboard and watch the resulting alert arrive in the live feed.
- **SF-524 — change-password dialog (#102).** Header user-menu dialog backed by `POST /api/v1/auth/change-password`.
- **SF-525 — dashboard help assistant (#105).** The existing chat panel is wired into the dashboard as a keyword-based help assistant (no LLM) that loads its starting questions from `/api/v1/chat/suggestions`.
- **SF-506 — analyst and viewer demo accounts (#94).** `scripts/seed_admin.py` can also seed `analyst` and `viewer` demo accounts alongside the admin user.
- **Server deployment infrastructure and Sprint 5 docs (#69, #90, #96–#99, #107, #108).** Retained under `deploy/`, `docs/` and `.github/workflows/` for future server deployments: Sprint 5 plan (`docs/SPRINT5_PLAN.md`, #69), production Compose override with no published infra ports and port check (`deploy/compose.prod.yml`, SF-503, #96), Caddy automatic-HTTPS reverse proxy (SF-504, #97), public-origin web build verification (SF-505, #107), daily PostgreSQL backup/restore scripts and systemd timers (SF-508, #98), production runbook and health/disk/memory check (`deploy/README.md`, SF-509, #99), manually triggered SSH deploy workflow (SF-512, #90), and the live acceptance checklist (`docs/SPRINT5_DEMO.md`, SF-510, #108).

### Changed
- **Sprint 5 — demo environment.** The Oracle Cloud deployment is dropped. SentinelFlow runs on a developer's computer with the existing Docker Compose stack and is shared with reviewers through a temporary Tailscale Funnel HTTPS address (`docs/DEMO_TAILSCALE.md`, `docs/SPRINT5_PLAN.md` §12). SF-501, SF-502, SF-511 and SF-512 are cancelled; the server files under `deploy/` stay for a later move to a server.
- **SF-526 — web cleanup and feature flags (#106).** Unused frontend components (3D scenes, the Leaflet threat map, the old alert feed and stat card, unused `ui/badge` / `ui/button`) are removed; `NEXT_PUBLIC_ENABLE_AI_CHAT` gates the dashboard assistant and `NEXT_PUBLIC_ENABLE_NETWORK_GRAPH` gates `/graph` and its links.

### Fixed
- **Graph page main view was always empty (SF-510).** `GET /api/v1/graph/data` compared the stored Neo4j `DATE_TIME` with an ISO string, which never matches; the query now uses `datetime($since)`.
- **Change-password dialog was clipped (SF-510).** The dialog rendered inside the blurred header, which became the containing block of its fixed overlay; it now renders in a portal on `document.body`.
- **Rings were listed once per member (SF-510).** A cycle is matched from each of its accounts; the ring queries now keep only the copy that starts at the smallest IBAN, so `GET /api/v1/graph/rings` lists each ring once. Ring ids come from SHA-1 instead of Python's per-process `hash`, so they no longer change when the API restarts.
- **KYC country filter missed ISO codes (SF-510).** The PEP list stores country names ("Türkiye") while requests send codes ("TR"); `same_country` now treats names, ISO codes and case/diacritic variants of the same country as equal.
- **Demo doc: the graph needs the detector (SF-510).** `docs/DEMO_TAILSCALE.md` §5 now says the graph page fills only while the Kafka detector writes to Neo4j, and gives the commands to start it with the generator.
- **Live API-only dashboard without mock fallback (SF-500, #91).** Removed mock fallback data on the dashboard so metrics and feeds show only live API data.
- **Turkish alert-type labels on linked case alerts (SF-500, #92).** Linked alerts on case detail views now render localized Turkish labels instead of raw alert-type identifiers.

### Security
- **Viewers can no longer submit transactions (SF-510).** `POST /api/v1/transactions` creates alerts, so a JWT for a `viewer` now gets `403`; analysts, admins and the `X-API-Key` service path are unchanged.
- **SF-507 — self-registration.** `POST /api/v1/auth/register` always creates a `viewer`; a `role` in the request body is ignored (it previously let an unauthenticated client open an admin account). `SENTINELFLOW_REGISTRATION_ENABLED=false` closes the endpoint with `403 registration_disabled`; production sets it, and other roles are created with `scripts/seed_admin.py`.

## [2.3.0] - 2026-11-20

### Added
- **Sprint 4 — ML pipeline v2 decision (ML-01).** ADR `docs/adr/0003-ml-pipeline-v2.md` (SAML-D source, time split with a locked test set, LightGBM + logistic baseline, threshold policy, numeric targets, budgets, artifact format, no-model behaviour) and the data/feature/artifact/API contract `docs/contracts/sprint4-ml-api.md`.
- **ML-02 — SAML-D canonical dataset.** `python -m sentinelflow.ml.samld_dataset --source archive.zip` writes `data/samld/<dataset_id>/transactions.parquet` + `manifest.json`: contract §1 fields (labelled UK↔Turkey / GBP↔TRY swap, ×50 amount), deterministic ids and display-only IBAN/name, chronological 70/15/15 split that never cuts a timestamp. Data card `docs/ml/samld-data-card.md` (source hash, CC BY-NC-SA 4.0 licence, column mapping) and full-data manifest `docs/ml/samld-manifest.json`. Raw and transformed data stay out of the repo.
- **ML-03 — feature set `fs-1`.** `sentinelflow.ml.features`: 15 ordered features (transaction + account history), one code path for training (`build_features_batch`) and serving (`AccountHistory.features_for` / `record`), batch/stream parity and future-leak tests against a reference written from the contract, shared fixture `tests/fixtures/ml/` (`python -m sentinelflow.ml.features` regenerates it).
- **ML-06 — fraud model loader and service (#21).** `sentinelflow.ml.serving` validates a LightGBM artifact (files, `SHA256SUMS`, `metadata.json` schema, feature set version and order, objective, threshold) and `FraudModelService` scores one feature vector with log-odds contributions and top-5 features; a missing or invalid artifact leaves the service up in `not_loaded` / `invalid` state and never scores. New setting `SENTINELFLOW_MODEL_DIR` (default `models/fraud/current`).
- **ML-06 — fraud model in the API (#21).** The API loads the artifact at startup and serves it: `GET /api/v1/ml/models` returns the active model and its metrics (always `200`, `status` `loaded` / `not_loaded` / `invalid`); `POST /api/v1/risk/score` returns score, threshold, log-odds `base_value` and top-5 contributions and `history_cold_start`, or `503 model_not_loaded`; health gets an `ml_model` component (overall `degraded` without a model). `POST /api/v1/transactions` records the fs-1 account history (the only path that does), returns `model_version` and raises `ml_model` alerts whose evidence freezes model version, threshold and contributions. `TransactionCreate` accepts optional `received_currency`, `sender_country`, `receiver_country`, `payment_type`.
- **ML-06 — Kafka detector on the same model (#21).** `processor.detector` drops the untrained IsolationForest / XGBoost / AutoEncoder ensemble and scores with the artifact the API serves (`build_scorer()`, `SENTINELFLOW_MODEL_DIR`): it records the fs-1 account history for Kafka ingestion, raises `ml_model` alerts with the contract §4.5 evidence (persisted to PostgreSQL, not only Kafka) and no second alert for a duplicate message; without a valid model it logs why and raises no ML alert. Naive ISO timestamps from Kafka messages are read as UTC.
- **ML-09 — ML guide (#24).** `docs/ml/README.md`: architecture from SAML-D to the served model, retraining commands with what each step refuses, a synthetic dry run without Kaggle, putting an artifact into service (local, Docker, verification, no-model behaviour), the CI jobs and a summary of the locked-test evaluation that separates measured from unmeasured numbers. Links the data card, the model card and `reports/ml04/report.md`.
- **SF-404 — browser tests (#59).** Playwright suite in `sentinelflow-web/e2e/` against the real API and the production web build: analyst login → alert → case → status change → timeline; viewer sees alerts and cases without write actions (and the API answers 403); the dashboard model card without a model and on a failing `/ml/models` with retry. `scripts/e2e_seed.py` creates the e2e users and a tagged alert per test and removes the test's data afterwards. New CI job *E2E (Playwright)* (PostgreSQL service, no retries) uploads traces, screenshots, videos and API/web logs when it fails.

### Changed
- **ML-07 — ML Pipeline workflow (#22).** `.github/workflows/ml-pipeline.yml` is rewritten on the ML-04/05 entry points. *Quality Gate* re-checks the committed locked-test report (`reports/ml04`) against the ADR 0003 targets in code and fails below target; *Training Pipeline* runs features → select → evaluate-test → package on a synthetic dataset (`python -m sentinelflow.ml.ci synthetic`, `fast` on push/PR, `full` weekly) and measures serving latency with real fs-1 vectors. Metrics go to the job summary; the artifact and reports are uploaded. The old inline-Python train/validate/benchmark/model-card jobs and the random-feature drift job are removed.
- `TransactionResponse.fraud_score` is `null` when no model is loaded (was a made-up `0.0`); new `model_version` field.
- `GET /api/v1/ml/models` and `GET /api/v1/ml/features` have new response shapes (contract §4.1, §4.6); health component `ml_ensemble` is now `ml_model`.
- `GET /api/v1/risk/stats` reports the account history counters (`history.recorded`, `duplicates`, `out_of_order`); `recorded` is 0 after a restart (ADR 0003 §4).
- `docker-compose.yml` mounts `./models` read-only into the API container and passes `SENTINELFLOW_MODEL_DIR`, so a packaged artifact can be served without rebuilding the image.
- README, `docs/architecture.md`, `docs/api.md` and the OpenAPI description describe the single LightGBM model; claims that were never measured (sub-100 ms end to end, 10,000+ tx/s, SHAP, ensemble, GNN, federated learning) are removed.
- Web landing page, page metadata and dashboard motor list describe the LightGBM model instead of Isolation Forest. The unmeasured 10,000 tx/s, <100 ms detection and <50 ms graph query figures are replaced by the measured locked-test numbers (model score p95 1.1 ms on the training machine, PR-AUC 0.62, recall 67%, from `reports/ml04/report.md`); the sample alert feed uses `ml_model` and says it is sample data.

### Removed
- **ML-08 — legacy ML code and heavy dependencies (#23).** Out of scope per ADR 0003 §1 and unused since ML-06: the ensemble / feature engine / explainer / dataset loader / train pipeline, XGBoost / CatBoost / AutoEncoder / GNN / temporal models, the competition dataset and `dataset_schema`, the federated package and the competition training scripts (kept at the `archive/ml-legacy-s4` tag). Core dependencies drop `torch`, `torch-geometric`, `xgboost`, `catboost`, `imbalanced-learn`, `shap` and the `federated` extra; `pyarrow` is now declared. A clean core install goes from 1.4 GB / 115 packages to 564 MB / 89 packages of site-packages, without PyTorch (CI checks it). `sentinelflow.ml` no longer imports anything at package import. Every module under `ml/` stays below 500 lines (`samld_dataset` display identities and time split moved to `samld_identity` / `samld_split`, same behaviour).
- `POST /api/v1/ml/train` and `GET /api/v1/ml/train/status` (training is offline, ADR 0003 §10); `POST /api/v1/risk/batch` and `GET /api/v1/risk/features`; the five-model `RiskScoringEngine` behind `risk/score`.
- `docs/mlops.md`, `docs/ml_model_cards.md` and `docs/benchmark.md`: they described the removed ensemble and numbers that were never measured; replaced by `docs/ml/README.md` and the model card.

### Fixed
- CI *Frontend Lint & Build* runs on Node 22 like `engines`, `.nvmrc` and the E2E job (was Node 20, SF-406). `scripts/e2e_seed.py` refuses a database whose name has no `e2e`, so a `.env` pointing at the development database is not filled with test accounts; the e2e tests also find a Windows `.venv` (SF-404 follow-up).
- ML Pipeline quality gate: a `selection.json` without the model checksum, or a report with missing keys, fails with a clear `GateError` instead of passing (`None == None`) or a `KeyError` traceback; the workflow also runs when `pyproject.toml` changes.
- Neo4j schema is now applied idempotently by a one-shot `neo4j-init` service after authenticated Bolt readiness; memory settings use Neo4j 5 names (SF-403).
- `AccountHistory` no longer keeps every transaction id for the life of the process: ids leave the duplicate set after the longest window (7 days of event time), and older duplicates are matched against the stored account events instead. Features are unchanged; memory no longer grows with the length of the stream.
- `build_features_batch` compares transaction ids as strings when masking duplicates, like the streaming path (`5` and `"5"` are one id).
- Ingesting the same transaction again returns its existing `ml_model` alert without broadcasting it or counting it again; an id the account history accepts as new is always scored against the current history, even if the duplicate-vector cache still holds it.
- Test artifacts are written with `\n` line endings so their checksums also match on Windows.
- `sentinelflow-detect` no longer crashes on start with its terminal dashboard (the default): the detector's start time is now UTC-aware like the uptime it is compared with.

## [2.2.0] - 2026-10-29

### Added
- **Sprint 3 — alert-to-case analyst workflow.** `CaseService` creates a case from alerts, links alerts, and changes status / priority / assignment / notes, each as one transaction with audit events; status transition rules, priority-based SLA (`sla_due_at`, `sla_breached`), structured `409`/`422` error codes. New `POST /api/v1/cases/{case_id}/alerts`; typed `GET /api/v1/cases/{case_id}/events`. Contract: `docs/contracts/sprint3-case-api.md`.
- Frontend: case detail page with audit timeline, alert → new/existing case flow, role-aware actions, Europe/Istanbul timestamps; all protected requests go through the shared auth client (single shared refresh). Vitest + Testing Library suite runs in CI.
- `sentinelflow.ml.dataset_schema`: single source of truth for the labelled transaction dataset, used by the ML Pipeline's validation and training jobs.
- Optional `federated` extra (`pip install -e ".[federated]"`) for the Flower adapter.
- JWT/RBAC enforcement on all data routes (`viewer` / `analyst` / `admin`), incl. `X-API-Key` fallback for transaction ingestion (`tests/test_api_auth.py`).
- `POST /api/v1/kyc/screen` endpoint backed by `CombinedScreener`.
- CORS whitelist via `CORS_ORIGINS` (wildcard mode disables credentials).
- Frontend Docker image (multi-stage, standalone) + compose `frontend` profile fix.
- Team workflow: `CONTRIBUTING.md`, PR template, `CODEOWNERS`, `.editorconfig`, pre-commit hooks, API contract gate (`scripts/export_openapi.py`), coverage gate (`--cov-fail-under=45`), `tsc --noEmit` in CI.
- **SF-402 — PostgreSQL CI job.** Alembic migrations run on a real PostgreSQL 16 (upgrade, downgrade, re-upgrade, schema compared with the ORM models) and two independent sessions race to put the same alert into two cases: exactly one wins, the loser gets `409 alert_already_linked` and leaves no case or audit event (`tests/test_postgres_cases.py`, marker `postgres`).
- Integration smoke tests for Redis geo (impossible travel) and Neo4j ring detection (`tests/test_integration_services.py`, marker `integration`); the CI integration job now runs real tests instead of selecting zero.

### Changed
- JWT library: `python-jose` → `PyJWT` (token format unchanged). CI security scan passes with no exceptions.
- `POST /api/v1/cases` returns `201` and requires `alert_ids`; `/cases/{id}/add-alert/{alert_id}` and `/alerts/{id}/link-case/{case_id}` are deprecated aliases that apply the same rules.
- CI runs on pull requests into `develop`; ML Pipeline validates data on ML pull requests.
- `CODEOWNERS`: each PR is reviewed by the other team member.
- Required secrets are now fail-fast: `POSTGRES_PASSWORD`, `NEO4J_PASSWORD`, `JWT_SECRET_KEY` (no silent defaults in app, detector, or compose).
- Core modules split into ≤500-line packages for navigability (import paths unchanged): `processor/detector/` (types, checks, publishing, runtime, service, cli), `processor/graph_engine/` (types, cypher, engine), `api/risk_scoring/` (schemas, engine, routes). OpenAPI schema verified byte-identical.
- Dependencies pruned to what is actually imported (dropped spacy, geopy, haversine, pyvis, slowapi, asyncio-throttle, aiofiles, hyperopt, tensorboard and the unused `[mlops]` extra).
- Version unified at `2.1.0` across `pyproject.toml`, package `__version__`, the API and the Docker image.
- `docs/api.md` and `docs/architecture.md` rewritten from the real route table and module layout (previous drafts described non-existent modules and services).
- `seed_admin.py`: no default admin password; auto-generates unless `SEED_ADMIN_PASSWORD` or `--no-generate`.
- Alembic migration 002 no longer inserts a well-known admin user (use `seed_admin.py`).
- README synced with actual routes, roles, versions and test counts.

### Fixed
- Test suite no longer hangs or segfaults on macOS when the XGBoost and PyTorch tests share a process (two OpenMP runtimes); `tests/conftest.py` pins `OMP_NUM_THREADS=1` on macOS.
- Refresh tokens were always rejected (the revoked-token filter compiled to a constant).
- ML Pipeline: data validation required a `user_id` column the generator no longer produces; training fed raw strings and the `fraud_type` label to the model.
- Fresh installs on Python 3.11+ lacked `greenlet` for the async SQLAlchemy engine (`sqlalchemy[asyncio]` now declared).
- Case responses omitted `alert_ids`, SLA and resolution fields; PATCH ignored `priority`; events were attributed to `system`.
- Frontend auth was silently disabled in the browser (`NEXT_PUBLIC_*` read dynamically).
- Ingestion path works end-to-end again: `requests` is now a declared dependency (kafka ingestor / http generator / replay scripts crashed on clean installs), the Docker builder copies `README.md` (hatchling metadata), and ingestion clients send `X-API-Key` (the endpoint 401'd everything since RBAC).
- Compose passes `SENTINELFLOW_API_KEY` + `CORS_ORIGINS` to the api container and auto-creates the Neo4j schema on first boot (`init_neo4j_schema.cypher` mounted into `/docker-entrypoint-initdb.d`).
- CI: pin `bcrypt>=4.0.1,<4.1` (passlib 1.7.4 incompatible with bcrypt>=4.1 — broke JWT tests), coverage floor set to 45%.
- CI: pin black (`>=26.5,<27`) and ruff (`>=0.15.22,<0.16`) to same ranges in pyproject, CI and pre-commit — formatter minor versions changed formatting and caused lint drift; `tool.black.target-version` pinned to `py310` to silence the 3.11-runner AST safety warning.
- Frontend called non-existent endpoints (`/graph/nodes`, `/graph/edges`, `/ml/predict`, `/ml/info`); aligned with backend + generated contract snapshot.

### Removed
- `python-jose` / `ecdsa`; `flwr` from the core dependencies (now the `federated` extra).
- Unwired/broken feature modules parked for rebuild (working versions will be re-added one by one): `compliance/` (MASAK/audit, imported only by its own tests), `monitoring/` (Prometheus/OTel suite, nothing consumed it — `/metrics` is hand-rolled), `detectors/` CLI shim (passed `--topic`/`--group` flags the detector parser does not accept; advertised non-existent `graph`/`geo` subcommands), `ml/benchmark.py`, `ml/replay_producer.py`, `dashboard/competition_dashboard.py`, `generator/http_gen.py` (all zero external references). Sources preserved in the `archive/unwired-features-20261005` tag.
- Unused observability dependencies with the monitoring package: `prometheus-client`, `opentelemetry-api/sdk/exporter-otlp`.
- Dead CLI subcommands (`detectors graph|geo`) targeting non-existent entry points.
- Echo-only CI jobs (`model-version`, `deploy-staging`, `deploy-production`).
- Stray root launcher scripts (`*.bat`, `test_api.py`, `verify_kafka.py`, `scripts/live_test.py` — stale ports/paths), unused Next.js placeholder SVGs and the dead `src/sentinelflow/security/` duplicate-auth package with its tests.
- Dead CI/config options: ML pipeline `data/**`/`models/**` push triggers (gitignored), the `deploy` dispatch option, `MLFLOW_TRACKING_URI`, and the phantom `sentinelflow-detector` Prometheus target.

### Security
- Removed all hardcoded credentials from repo (incl. bcrypt hash of `Admin123!` in migration history and a Neo4j password in `init_neo4j_schema.cypher` comments).
- JWT: the silent insecure-key fallback is gone; `JWT_SECRET_KEY` unset now fails at startup and at every token operation.
- CI security scans are blocking gates (bandit + pip-audit, scanning the real dependency tree); MD5 fingerprinting/bucketing marked `usedforsecurity=False`; pickle/torch loads of self-saved artifacts annotated with justified `# nosec`.
