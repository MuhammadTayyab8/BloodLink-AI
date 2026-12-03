# 🩸 BloodLink AI: Agentic Emergency Blood Dispatcher

A family in Karachi needs 2 bottles of O- by tonight. Today they post in WhatsApp groups and phone strangers.
**BloodLink AI** lets them send one WhatsApp message or a photo of the doctor's slip. From there, AI agents handle the
work: they check the request is real, decide which nearby donors to contact and when, read donors' replies in Roman Urdu,
and keep the family updated with exact dates and times until the blood is secured.

Built for **DevFest Pakistan 2026 Buildathon (GDG Live Pakistan)** with **Gemini + Google ADK**.

**🔴 Live demo:** https://bloodlink-ai-nu.vercel.app (Next.js + FastAPI on Vercel, Postgres on Neon)

![Dashboard](image-2.png)

---

## 1. What makes it agentic (not just automation)

Four Google ADK agents make the decisions. Plain Python code (`services.py`) runs the safety rules that an AI must never break.

| Agent | Decides | Tools it can call |
| --- | --- | --- |
| **Intake Agent** | Turns a chat or WhatsApp message (English, Urdu, Roman Urdu) or a **requisition-slip photo** into a request. Converts "kal subah 9 baje" into a real date. Asks for whatever is missing. | `create_blood_request`, `check_my_requests` |
| **Screening Agent** | Is this request genuine? Holds suspicious ones (unknown hospital, very many units, no slip, spammy text) for an operator, so **no donor is contacted for a fake request**. | `submit_screening` |
| **Coordinator Agent** | Runs on a schedule for each open request. It looks at replies, "maybe" donors, the time left and the remaining donor pool, then chooses one: **send a wave (size and radius)**, **wait N minutes**, **escalate**, or **message the family**. | `send_wave`, `wait_and_review`, `escalate_request`, `message_requester` |
| **Donor Reply Agent** | Understands free-text replies such as *"office ke baad 6 baje aa sakta hoon"* and records them as Maybe, available 18:00. Also handles "I donated last month" and "the donation is done". | `record_reply`, `report_donation`, `update_last_donation`, `ask_operator` |

**Guardrails (code, not AI):** blood-group compatibility, a 90-day gap between donations, never contacting the same donor twice
for one request, a maximum wave size and number of waves, and signed (HMAC) links. The agents can only act through tools,
and each tool only touches the request held in that agent's session.

**It never stops working:** the LLM chain runs **Gemini → Groq → OpenRouter**. A model that fails or is rate-limited is skipped
for a while. If every model is down, each agent has a **rule-based fallback**, so requests still move. The UI shows
which model made each decision.

```
 WhatsApp / Chat / Form / MCP client
              │
        Intake Agent ──► Screening Agent ──► (clear) ──► Wave 1 ──► donors (WhatsApp template + email)
              │                 └──► (review) ─► Operator approves / rejects
              ▼
   Monitor (every 60 s) ──► Coordinator Agent ──► wave · wait · escalate · update family
                                                       ▲
   donor replies (WhatsApp text, buttons, email links, reply page) ──► Donor Reply Agent
```

![Agents](image.png)

---

## 2. Project layout

```
backend/
  app/
    config.py        all settings from .env (LLM chain, channels, WhatsApp, SMTP)
    llm.py           FallbackLlm: Gemini → Groq → OpenRouter with cooldowns
    agents.py        the 4 ADK agents, their tools and rule fallbacks
    services.py      business logic and safety rules (no AI)
    scheduler.py     background monitor: expiry, reviews, verification
    whatsapp.py      Meta WhatsApp Cloud API (send, webhook parsing, media)
    email_utils.py   HTML emails with dates, signed links
    mcp_server.py    MCP server (stdio + HTTP at /mcp)
    fast_api_app.py  REST API, webhook, reply pages
    models.py, database.py, time_utils.py
  scripts/reset_db.py   reset + 40 demo donors
  tests/test_flow.py    end-to-end tests (no keys needed)
frontend/               Next.js 16 operator dashboard + public request page
```

All times are stored in UTC and shown in **Pakistan time (PKT)**, e.g. `Wed, 25 Nov 2026, 3:45 PM PKT`.

---

## 3. Run locally

Needs Python 3.13 with [uv](https://docs.astral.sh/uv/), and Node 20+.

```bash
# backend
cd backend
cp .env.example .env            # add at least GEMINI_API_KEY (free at aistudio.google.com)
uv sync
uv run python scripts/reset_db.py   # demo donors (use --empty for none)
uv run python main.py               # http://localhost:8000

# frontend (new terminal)
cd frontend
npm install
npm run dev                         # http://localhost:3000
```

With no keys at all it still runs: emails and WhatsApp are **simulated** (visible under *Messages & Inbox*), and agents use rules.

**Try the agents:**
1. On the home page, click *Request Blood* → chat: `2 bottle O- chahiye Indus Hospital, kal subah 9 baje tak`, or attach a slip photo.
2. Open the request: you'll see the screening verdict, Wave 1 and *Agent Decisions*, each with its model badge.
3. Go to *Messages & Inbox* → *WhatsApp* → send as donor `03001000001`: `office ke baad 6 baje aa sakta hoon`.
4. Ask for `8 units` at an unknown hospital: the Screening Agent holds the request for review.

**Tests:** `cd backend && uv run pytest -q`. These cover the full flow, rule fallbacks, the Gemini→Groq failover, and real ADK tool calls driven by a scripted fake LLM.

**ADK dev UI:** `cd backend && uv run adk web` (loads the Intake Agent from `app/agent.py`).

---

## 4. Configuration (`backend/.env`)

Every option is listed in [`backend/.env.example`](backend/.env.example). The main ones:

| Variable | Meaning |
| --- | --- |
| `GEMINI_API_KEY`, `GROQ_API_KEY`, `OPENROUTER_API_KEY` | Fallback chain, used in this order. `*_MODELS` takes a comma-separated list of models. |
| `LLM_PROVIDERS` | Optional JSON array `[{model, api_key, base_url, vision}]` for full control (any OpenAI-compatible server). |
| `NOTIFY_CHANNELS` | `email`, `whatsapp` or `email,whatsapp`. Can also be changed later in the Settings page. |
| `DATABASE_URL` | SQLite locally (default). Postgres in production, e.g. Neon: `postgresql://...?sslmode=require`. `POSTGRES_URL` is also accepted. |
| `BASE_API_URL` | Public backend URL. Used in email links and for the WhatsApp webhook. |
| `FRONTEND_URL` | Public frontend URL. Used for the family's live tracking link in emails. |
| `ADMIN_EMAIL`, `ADMIN_PASSWORD` | Operator login for the dashboard. |
| `SESSION_SECRET` | Frontend only. Signs the dashboard session cookie. |
| `LINK_SIGNING_SECRET` | Long random string. Signs accept/decline links. |
| `MCP_API_KEY` | Bearer token for the HTTP MCP endpoint (leave empty to disable it). |
| `DISABLE_MONITOR` | `1` to turn off the built-in loop and call `POST /api/monitor/tick` from Cloud Scheduler instead. |

---

## 5. WhatsApp setup (Meta Cloud API)

The free **test number** in your Meta app can message up to **5 verified phone numbers** at no cost. That is enough for a demo.

1. **developers.facebook.com** → your app → *WhatsApp* → *API Setup*. Copy the **Phone number ID** into
   `WHATSAPP_PHONE_NUMBER_ID`, and a token into `WHATSAPP_TOKEN`. The temporary token lasts 24 h; for a permanent one, create a
   System User token in Business Settings with `whatsapp_business_messaging` permission.
2. Under *To*, add and verify the phone numbers you'll test with.
3. *App settings → Basic* → copy the **App secret** into `WHATSAPP_APP_SECRET`. Incoming webhooks are then signature-checked.
4. *WhatsApp → Configuration → Webhook*:
   - Callback URL: `https://<your-backend>/api/whatsapp/webhook`
   - Verify token: the value of `WHATSAPP_VERIFY_TOKEN` (default `redline-verify`)
   - Subscribe to the **messages** field.
5. Create the message template below. WhatsApp only allows a business to *start* a conversation with an approved template.
   Once a donor replies, the agents can answer freely for 24 hours.

### Template to submit: `blood_request_alert`

- **Category:** Utility  **Language:** English (`en`)
- **Body:**

  ```
  Assalam o Alaikum {{1}}, a patient urgently needs {{2}} blood at {{3}}.
  Needed by: {{4}}.
  Can you donate? Reply Yes or No, or tell us when you can come.
  ```
- **Sample values:** `Ali` · `O-` · `Indus Hospital` · `Wed, 25 Nov 2026, 6:00 PM PKT`
- **Buttons (Quick reply):** `Yes, I can donate` · `No, not this time`

Until the template is approved, sending will fail with a template error, which is shown as *failed* in the conversation.
Email still goes out if that channel is on.

---

## 6. Deploy

### Option A: Vercel + Neon (used for the live demo)

The repo root has a `vercel.json` that deploys both apps as **one Vercel project on one domain**:

| Path | Goes to |
| --- | --- |
| `/api/auth/login`, `/api/auth/logout`, `/api/auth/session` | Next.js (session cookie routes) |
| `/api/*`, `/mcp/*`, `/health` | FastAPI (`backend/main.py`) |
| everything else | Next.js |

1. Import the GitHub repo in Vercel and keep Root Directory as `./`. Vercel detects both services from `vercel.json`.
2. **Storage → Create Database → Neon (Free)** and connect it to the project. This sets `DATABASE_URL`.
3. Add environment variables: `GEMINI_API_KEY` (and `GROQ_API_KEY` as backup), `ADMIN_EMAIL`, `ADMIN_PASSWORD`,
   `LINK_SIGNING_SECRET`, `SESSION_SECRET`, `DISABLE_MONITOR=1`, plus SMTP / WhatsApp keys if used.
   Do **not** set `NEXT_PUBLIC_API_URL`: the browser calls the same domain, and the Next.js server reaches FastAPI
   through the `BACKEND_URL` service binding that Vercel injects.
4. Deploy, then set `BASE_API_URL` and `FRONTEND_URL` to the Vercel domain and **Redeploy**.
5. Check `https://<domain>/health`.

Vercel runs the backend as serverless functions, so the background monitor loop does not run there. Trigger follow-ups
with `POST /api/monitor/tick` (admin token) from any external cron, or use Option B for an always-on backend.

### Option B: Google Cloud Run

```bash
cd backend
gcloud run deploy bloodlink-api --source . --region asia-south1 \
  --allow-unauthenticated --min-instances 1 --no-cpu-throttling \
  --set-env-vars "NOTIFY_CHANNELS=email,whatsapp,BASE_API_URL=https://<this-service-url>,FRONTEND_URL=https://<frontend-url>" \
  --set-secrets "GEMINI_API_KEY=gemini-key:latest,LINK_SIGNING_SECRET=link-secret:latest,WHATSAPP_TOKEN=wa-token:latest,DATABASE_URL=db-url:latest"
```

- `--min-instances 1 --no-cpu-throttling` keeps the monitor loop running. Alternatively, set `DISABLE_MONITOR=1` and add a
  Cloud Scheduler job that sends `POST /api/monitor/tick` every minute.
- Use Postgres (e.g. Neon or Cloud SQL) for `DATABASE_URL`. The SQLite file is lost whenever an instance restarts.
- Set `BASE_API_URL` to the service URL after the first deploy, then update the WhatsApp webhook to point at it.
- Frontend: deploy `frontend/` (Cloud Run, Firebase App Hosting or Vercel) with `NEXT_PUBLIC_API_URL=https://<backend-url>`.

---

## 7. MCP server

Hospital staff can let their own AI assistant (Claude Desktop, Gemini CLI, etc.) use BloodLink AI. The tools are
`search_donors`, `list_active_requests`, `get_request`, `create_blood_request`, `send_outreach_wave` and `escalate_request`.

- **Local (stdio):** `uv run python -m app.mcp_server` (run from `backend/`).
- **Remote (HTTP):** `https://<backend>/mcp/` with header `Authorization: Bearer <MCP_API_KEY>`.

Requests created over MCP go through the same Screening Agent and safety rules.

---

## 8. Known limits

- Operator login is a single admin account (`ADMIN_EMAIL` / `ADMIN_PASSWORD`). Real use needs per-hospital accounts and roles.
- On Vercel (serverless) the 60-second monitor loop does not run by itself. Call `/api/monitor/tick` from a cron, or use Cloud Run.
- The WhatsApp test number only reaches verified numbers. Going live needs Meta business verification.
- Donor locations use approximate Karachi area centroids, not exact addresses.
