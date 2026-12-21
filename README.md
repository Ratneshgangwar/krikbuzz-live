# Krikbuzz Live
Mumbai Waves play Delhi Kites in an always-running five-over simulation. Watch without an account, or sign in to predict overs and join chat.

## Run locally
Use Python 3.12. From the project directory run:

    python -m venv .venv
    source .venv/bin/activate
    pip install -r requirements.txt
    cp .env.example .env
    set -a
    . ./.env
    set +a
    python server.py

Open http://localhost:8080. The demo resumes from SQLite after a restart. Set AI_KEY in the environment to enable the OpenAI-compatible provider. The sample URL and model target Groq. Keep provider keys and the bootstrap ADMIN_PASSWORD in your host's secret manager. ADMIN_EMAIL and ADMIN_PASSWORD create an admin only on first use of a new email.

## Test logins
For disposable local accounts run `python seed_local.py`, then `DATABASE=local-test.db python server.py`. The fan is fan@example.test and the admin is admin@example.test. Both use Practice-match-123. Production uses its own database.

## Tests and feature status
Run `python -m unittest -v`. The loopback test covers signup, login, role enforcement, 50 WebSocket clients, replay, REST history, extras, prediction uniqueness/locking/scoring, chat limits, blocking abuse and grounded Q&A. The responsive browser client includes connection status, labelled controls and a native account dialog.

The base simulator, persistence and fan interactions run without a provider. AI_KEY enables asynchronous grammar-constrained commentary writing, question intent classification and chat moderation. In offline mode they use delivery templates, explicit question patterns and a small English abuse filter respectively. Provider integration requires verification with a real key. The optional features and their configuration are described below.

## Deployment
Build with `docker build -t krikbuzz .`. Run one always-on replica with a persistent volume mounted at /data, a TLS reverse proxy with WebSocket upgrade support and the environment variables from .env.example. For example, `docker run --env-file .env -e DATABASE=/data/match.db -p 8080:8080 -v krikbuzz-data:/data krikbuzz`. Configure the host to restart the service and preserve its disk through January 31. Health probe is GET /api/health. Check a real incognito session and repeat fan-out tests across the public internet before submission.

## AI usage log
Codex generated the server, browser UI, tests and documentation from the assignment and ran the local contract suite. Runtime AI receives delivery facts and permitted factual wording for commentary, the question for classification, or the fan message for moderation. It receives no passwords or session tokens.

## Windows upgrade and role-based sign-in

Stop the old server with Ctrl+C. Extract the new archive into a fresh folder. Copy your old match.db into the new folder after the old process has exited (include matching -wal and -shm files if still present). Leave your original folder as a backup. Open CMD in the new folder containing server.py:

    py -3.12 -m venv .venv
    .venv\Scripts\python.exe -m pip install -r requirements.txt
    .venv\Scripts\python.exe create_admin.py
    .venv\Scripts\python.exe server.py

Use a separate administrator email. The password prompt hides typing. Visit http://127.0.0.1:8080, open Sign in, select Admin and use that account to simulate a delivery. Existing fans select Fan. New accounts created in the UI are always fans. Sign-out revokes the server session. API login accepts an optional portal of fan or admin; omitting it retains the original assignment contract.

In CMD, set host environment variables before starting the process, e.g. set AI_KEY=your-provider-key. The local Python process reads environment variables; Docker Compose reads .env. Never commit a real key.

## Optional features

* **Two WebSocket instances.** Copy .env.example to .env and run docker compose up --build. Ports 8080 and 8081 share SQLite on a local Docker volume. Redis distributes live events. Only the primary runs the simulator; gateway writes go to the primary. This topology is for two containers on one machine. Use a shared database server for separate machines.
* **Innings highlights.** Each completed innings publishes three stored facts immediately. When configured, the model ranks three facts and the server validates the indices. GET /api/matches/demo/summary returns the latest completed innings.
* **Offline scorecard.** Visit once online over HTTPS or localhost and allow the service worker to install. Reload offline to see the latest saved scoreboard and recent deliveries. Posting and predictions require connectivity.
* **Voice.** On browsers with SpeechRecognition support the microphone button transcribes a question and sends it through the same stored-data Q&A endpoint. Browser permissions apply.
* **Wicket push.** Install requirements-extras.txt, run python make_push_keys.py once, and configure the printed public key, private PEM path and VAPID_CONTACT (mailto address). In Docker, mount the private PEM read-only and set its container path. Use HTTPS and opt in through Enable notifications. Supported services are FCM, Mozilla and Apple. Expired subscriptions are removed on delivery failure.
* **Live-link verification.** Run python verify_live.py https://YOUR-HOST with synchronized client/server clocks. The script connects 50 clients, measures five deliveries after warm-up and checks reconnect replay. Repeat on the public URL in addition to testing an incognito session.

## Verification scope
The offline tests exercise portal mismatch, admin simulation, token revocation, legal deliveries, summary validation, grounded commentary acceptance/rejection and moderation outcomes with a mocked provider. No provider fees or real notification delivery occur during tests. Public-host, real provider, device push, speech recognition, offline browser and Docker/Redis checks must be repeated in their target environments.

## Submission description
Krikbuzz Live streams a five-over cricket match with predictions, chat, live standings and role-specific sign-in.
Python, SQLite and WebSockets persist every delivery and replay missed balls. Match Q&A formats facts from stored data.
Next, I would move multi-host storage to Postgres and benchmark public fan-out at higher concurrency.
