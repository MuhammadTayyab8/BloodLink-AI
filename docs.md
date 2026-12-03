# BloodLink AI: Complete Guide (from zero)

This guide explains everything: what the app does, how to install it from nothing, how to get every key,
how to use every page and feature, what happens behind the scenes, how to deploy, and how to fix common problems.

---

## Contents

1. [What the app does](#1-what-the-app-does)
2. [Who uses it](#2-who-uses-it)
3. [Install from zero](#3-install-from-zero)
4. [Get your keys](#4-get-your-keys)
5. [Configure `.env`](#5-configure-env)
6. [Start the app](#6-start-the-app)
7. [Using the app: the family / requester](#7-using-the-app-the-family--requester)
8. [Using the app: the donor](#8-using-the-app-the-donor)
9. [Using the app: the operator dashboard](#9-using-the-app-the-operator-dashboard)
10. [The full life of one request](#10-the-full-life-of-one-request)
11. [The four AI agents](#11-the-four-ai-agents)
12. [Safety rules the AI cannot break](#12-safety-rules-the-ai-cannot-break)
13. [AI model fallback (Gemini → Groq → OpenRouter → rules)](#13-ai-model-fallback)
14. [Settings explained](#14-settings-explained)
15. [WhatsApp setup (step by step)](#15-whatsapp-setup-step-by-step)
16. [Email setup](#16-email-setup)
17. [MCP server](#17-mcp-server)
18. [Deploy to Google Cloud Run](#18-deploy-to-google-cloud-run)
19. [Tests](#19-tests)
20. [Demo script for judges](#20-demo-script-for-judges)
21. [API reference](#21-api-reference)
22. [Troubleshooting](#22-troubleshooting)
23. [Known limits](#23-known-limits)

---

## 1. What the app does

When a patient needs blood, families usually post in WhatsApp groups and phone strangers for hours.
BloodLink AI does this work for them:

1. The family sends a message (chat, WhatsApp, or a form), or just a **photo of the doctor's slip**.
2. AI reads it and creates a **blood request** (blood group, units, hospital, deadline).
3. AI **checks whether the request is genuine**, so donors are never sent fake requests.
4. The system finds **compatible, eligible donors near the hospital** and contacts them in small groups called **waves**,
   on WhatsApp, email, or both.
5. Donors reply in their own words ("haan aa jaunga", "6 baje ke baad"). AI understands the reply and records it.
6. An AI coordinator watches every open request. It decides whether to contact more donors, wait, or escalate.
7. The family gets updates with **exact dates and times (Pakistan time)** until the blood is secured.
8. Afterwards, the system asks whether the donation really happened and updates the donor's record.

---

## 2. Who uses it

| Person | Where they use it | What they do |
| --- | --- | --- |
| **Family / requester** | Home page chat or form, or WhatsApp | Asks for blood and gets updates |
| **Donor** | WhatsApp, email links, or the reply page | Says yes / no / maybe |
| **Operator** (blood bank / NGO staff) | Dashboard at `/dashboard` | Watches requests, approves suspicious ones, manages donors and settings |
| **Hospital AI assistant** (optional) | MCP server | Searches donors and creates requests from tools like Claude Desktop or Gemini CLI |

---

## 3. Install from zero

You need three tools.

| Tool | Why | Get it |
| --- | --- | --- |
| **Git** | Download the code | https://git-scm.com |
| **uv** (Python manager) | Runs the backend. It installs Python 3.13 for you. | Windows PowerShell: `powershell -c "irm https://astral.sh/uv/install.ps1 \| iex"` · Mac/Linux: `curl -LsSf https://astral.sh/uv/install.sh \| sh` |
| **Node.js 20+** | Runs the frontend | https://nodejs.org (LTS) |

Then:

```bash
git clone <your-repo-url> blood-donor-matching
cd blood-donor-matching

# backend dependencies
cd backend
uv sync

# frontend dependencies
cd ../frontend
npm install
```

---

## 4. Get your keys

**Only one LLM key is really needed.** Everything else is optional; without it, that feature is simulated.

| Key | Needed for | Where to get it | Cost |
| --- | --- | --- | --- |
| `GEMINI_API_KEY` | AI agents (first choice) | https://aistudio.google.com → *Get API key* | Free tier |
| `GROQ_API_KEY` | Backup AI | https://console.groq.com → *API Keys* | Free tier |
| `OPENROUTER_API_KEY` | Second backup AI | https://openrouter.ai → *Keys* (use `:free` models) | Free models |
| Gmail App Password | Real emails | Google Account → Security → 2-Step Verification → *App passwords* | Free |
| WhatsApp token + phone number ID | Real WhatsApp | See [section 15](#15-whatsapp-setup-step-by-step) | Free test number |

Free AI keys run out quickly. That's why the app tries the next provider automatically (see [section 13](#13-ai-model-fallback)).

---

## 5. Configure `.env`

```bash
cd backend
cp .env.example .env        # Windows: copy .env.example .env
```

Open `backend/.env` and fill in what you have:

```env
# AI (tried in this order)
GEMINI_API_KEY=your-gemini-key
GROQ_API_KEY=your-groq-key
OPENROUTER_API_KEY=your-openrouter-key

# How to contact people: email, whatsapp, or email,whatsapp
NOTIFY_CHANNELS=email,whatsapp

# Must be a long random string (used to sign the yes/no links in emails)
LINK_SIGNING_SECRET=put-a-long-random-string-here

# Where the backend and frontend are reachable
BASE_API_URL=http://localhost:8000
FRONTEND_URL=http://localhost:3000
```

Every option is described in [`backend/.env.example`](backend/.env.example).

**Choosing several models per provider:**

```env
GEMINI_MODELS=gemini-4-hydrogen,gemini-4-neon,gemini-3.5-flash-lite
GROQ_MODELS=llama-3.3-70b-versatile
OPENROUTER_MODELS=meta-llama/llama-3.3-70b-instruct:free
```

**Full control (any OpenAI-compatible server).** If set, this replaces the keys above:

```env
LLM_PROVIDERS='[{"model":"gemini/gemini-4-hydrogen","api_key":"...","vision":true},
                {"model":"groq/llama-3.3-70b-versatile","api_key":"..."},
                {"model":"openai/my-model","base_url":"https://my-server/v1","api_key":"..."}]'
```

`vision: true` means the model can read photos (needed for slip photos). Gemini has it on by default.

The frontend needs one setting only if the backend is not on `localhost:8000`.
Put it in `frontend/.env.local`:

```env
NEXT_PUBLIC_API_URL=https://your-backend-url
```

---

## 6. Start the app

**First time only:** create the database with 40 demo donors:

```bash
cd backend
uv run python scripts/reset_db.py          # demo donors
# or: uv run python scripts/reset_db.py --empty   (no donors)
```

> ⚠️ `reset_db.py` **deletes all data**. Don't run it on a real database.

**Every time** (two terminals):

```bash
# Terminal 1: backend → http://localhost:8000
cd backend
uv run python main.py

# Terminal 2: frontend → http://localhost:3000
cd frontend
npm run dev
```

Check the backend at http://localhost:8000/health. It shows the time, whether WhatsApp is live, and how many AI providers are loaded.

| Page | URL |
| --- | --- |
| Public home page (families) | http://localhost:3000 |
| Operator dashboard | http://localhost:3000/dashboard |
| API docs (Swagger) | http://localhost:8000/docs |

---

## 7. Using the app: the family / requester

### Option A: AI chat (home page)

1. Open http://localhost:3000 → click **Request Blood Immediately** → **Chat** tab.
2. Enter your **email** (required, so updates can reach you).
3. Type naturally, in English, Urdu or Roman Urdu. For example:
   - `2 bottle O- chahiye Indus Hospital, kal subah 9 baje tak, patient Ahmed`
   - `Need B+ urgently at Aga Khan for surgery tomorrow 5pm`
4. **Or click the 📷 camera button** and attach a photo of the doctor's requisition slip.
   The AI reads the blood group, units and hospital from it.
5. If something is missing, the AI asks for it. When the request is created you see **Request Dispatched!**
   and a **Track Live Link** button.

### Option B: Form

On the **Form** tab, fill in patient ID, hospital, blood group, units, urgency, **Blood Needed By** (date and time),
email, phone (optional), and notes. Then submit.

### Option C: WhatsApp (when WhatsApp is configured)

Send a message or slip photo to the business WhatsApp number. The same Intake Agent replies in the chat.
Your phone number is saved as the contact.

### What the family receives

- A **confirmation email** with the request number, deadline and a tracking link.
- An **update** each time a donor accepts.
- A message if the request is **escalated** (not enough donors before the deadline).
- A **summary** when the request is fulfilled, or a notice if it expired.
- A **verification question** later: "Did the donor actually donate?"
- If a phone number was given, the same updates on WhatsApp.

All times are shown in Pakistan time, for example `Wed, 25 Nov 2026, 3:45 PM PKT`.

---

## 8. Using the app: the donor

A donor is contacted when they match a request. They can answer in several ways:

| Channel | How the donor replies |
| --- | --- |
| **WhatsApp** | Taps **Yes, I can donate** / **No, not this time**, or types anything ("6 baje ke baad aa sakta hoon", "I donated last month") |
| **Email** | Clicks **Accept** or **Decline** (signed, tamper-proof links), or **Reply with a message** |
| **Reply page** | The "Reply with a message" link opens a small web page where they can write in their own words |

The **Donor Reply Agent** understands the message:

| Donor writes | Recorded as |
| --- | --- |
| "haan aa jaunga" / "yes" | **Accepted**. The donor gets hospital directions and the deadline, and is asked to bring their CNIC. |
| "nahi, busy hoon" | **Declined** |
| "office ke baad 6 baje" | **Maybe**, available at 6:00 PM |
| "maine last month donate kiya" | Last donation date is updated. They become ineligible for 90 days. |
| "donation ho gaya" | Donation is marked completed |
| Something unclear | Passed to a human operator |

If the request is already fulfilled, the donor is thanked and told they're no longer needed.

About 60 minutes after accepting (this is configurable), the donor and the family are each asked whether the donation happened.
When it's confirmed, the donor's **donation count** and **last donation date** are updated automatically.

---

## 9. Using the app: the operator dashboard

Open http://localhost:3000/dashboard. The left sidebar has these pages:

### Dashboard
Key numbers at a glance: active requests, confirmed donors, success rate, average match time, units secured today,
pending responses, and requests **under review**. Below that is a list of urgent requests (click one to open it),
plus the latest AI activity.

### Blood Requests
- A table of all requests. You can filter by hospital, blood group and status
  (Screening, Under Review, Active, Fulfilled, Expired, Canceled).
- **+ New Request** creates a request for someone by phone.
- **Click a request** to open its detail panel, which refreshes itself every 8 seconds:
  - Patient, hospital, **requested time**, **needed by**, and time left.
  - A progress bar of units secured.
  - **Screening result**: "looks genuine" (green) or "needs human review" (amber), with the reason.
  - **Requisition slip summary**, if a photo was sent.
  - **"Coordinator Agent reviews again in …"**, the next time the AI will look at this request.
  - **Operator Review** (only when *Under Review*): **Approve & contact donors** or **Reject request**.
  - **Operator Interventions** (only when *Active*):
    - **Launch Next Wave**: contact more donors now.
    - **Escalate to Critical**: raise the alarm.
    - **Fulfill Request Manually**: mark it done, for example if blood came from elsewhere.
  - **Agent Decisions**: every AI decision with its reason, a **model badge**
    (Gemini / Groq / OpenRouter / Rule fallback) and the time.
  - **Outreach Waves**: each wave, why it was sent, and every donor's distance, status
    (Pending / Accepted / Declined / Maybe / No Response / Not Needed), available time, note and donation check.
  - **Conversations**: WhatsApp and reply-page messages, as chat bubbles.
  - **Audit Timeline**: everything that happened, in order.

### Donors Directory
See, search, add and edit donors: name, phone (WhatsApp), email, blood group, area, availability,
last donation date and donation count.
**Add your own phone number as a donor** to test WhatsApp for real.

### Hospitals
Requests grouped by hospital.

### AI Activity Feed
Every action by every agent across all requests. Filter by agent (Intake, Screening, Coordinator, Donor Reply,
Outreach, Operator, Monitor) or search the text. Each entry shows the model that made it.
Click a request number to jump to that request.

### Analytics
Charts: request trends, demand by blood group, donor response rate, fulfillment rate,
hospital distribution, and agent activity.

### Messages & Inbox
- **Notifications**: system alerts (escalations, requests held for review, donor replies that need a human).
- **Email Outbox**: a copy of every email sent or simulated. You can **click the Accept/Decline links inside**
  to test the donor flow.
- **WhatsApp Conversations**: every WhatsApp message in and out, with its status
  (sent / simulated / failed / received).
  - **Test as a donor or family**: type a phone number and a message to act like someone writing on WhatsApp.
    A **donor's number** goes to the Donor Reply Agent; an **unknown number** goes to the Intake Agent.
    This only works while real WhatsApp is not configured, so nobody can impersonate a real donor.

### Settings
- **Notification channels**: tick Email and/or WhatsApp. A green dot means real; amber means simulated.
- **Dispatch rules**: see [section 14](#14-settings-explained).
- **AI model fallback chain**: the order the models are tried in. Read-only; it comes from `.env`.

---

## 10. The full life of one request

```
 created ──► Screening ──► clear ──────────────► Active ──► Fulfilled
                │                                  │  ▲
                └──► review ─► Under Review ──► Approve      ├──► Expired (deadline passed)
                                    │                        │
                                    └──► Reject ──► Canceled ◄┘
```

Step by step:

1. **Created** (from chat, form, WhatsApp or MCP). Status: **Screening**. The family gets a confirmation email.
   - If the deadline is within the *Critical threshold* (default 2 hours), urgency is raised to **Critical** automatically.
2. **Screening Agent** checks it:
   - **Clear** → status becomes **Active** and **Wave 1** is sent straight away.
   - **Review** → status becomes **Under Review**. No donor is contacted until an operator approves.
   - Safety net: if screening gets stuck for more than 3 minutes, the request is opened anyway, so a real emergency is never blocked.
3. **Wave 1**: the nearest compatible, eligible donors are contacted. The default count is units needed × *donors per unit* (3).
4. **Donors reply**, and the Donor Reply Agent records each answer.
5. **The monitor** runs every 60 seconds. When a request's review time arrives:
   - Donors who haven't replied within the reply window are marked **No Response**.
   - The **Coordinator Agent** decides what happens next:
     - **Send a wave**: choose how many donors and how far away.
     - **Wait**, for example because a "maybe" donor can arrive before the deadline.
     - **Escalate**, if the deadline is close and too few donors are found.
     - **Message the family** with a progress update.
6. **Fulfilled**, when confirmed units ≥ units needed. Remaining pending donors become **Not Needed**,
   and the family gets a summary.
7. **Verification**: after the follow-up delay, the donor and family are asked whether the donation happened.
   - Yes → the donor's record is updated.
   - No → the unit is removed and the request **reopens** to find another donor.
8. **Expired**: if the deadline passes before fulfillment, the family is told.

---

## 11. The four AI agents

All four are **Google ADK agents** in `backend/app/agents.py`. An agent can only act by calling its tools,
and the tools only touch the request in that agent's session.

| Agent | Runs when | Tools | Fallback without AI |
| --- | --- | --- | --- |
| **Intake** | Someone chats, writes on WhatsApp, or sends a slip photo | `create_blood_request`, `check_my_requests` | Chat asks the user to use the form |
| **Screening** | A new request is created | `submit_screening` (clear / review) | Review if the same contact made 3+ other requests in 24 h, or if 6+ units are asked without a slip |
| **Coordinator** | Each time the monitor reviews a request | `send_wave`, `wait_and_review`, `escalate_request`, `message_requester` | Send the next wave; escalate if no donors are left or the wave limit is reached |
| **Donor Reply** | A donor writes on WhatsApp or the reply page | `record_reply`, `report_donation`, `update_last_donation`, `ask_operator` | Keyword matching (yes / haan / ok vs. no / nahi / busy); anything else goes to a human |

The Coordinator receives a full snapshot of the request: units still needed, time left, every wave,
every donor's status, available time and note, how many uncontacted donors are left at each distance,
and its own previous decisions.

---

## 12. Safety rules the AI cannot break

These are written in plain code (`backend/app/services.py`), so no AI answer can bypass them:

- **Blood compatibility**: only compatible groups are contacted (e.g. O- can give to everyone; AB+ can receive from everyone).
- **90-day rule**: a donor who gave blood in the last 90 days is never contacted.
- **Never twice**: a donor is never contacted twice for the same request.
- **Wave limits**: at most 20 donors per wave. Waves are capped at the setting plus 2 extra for emergencies.
- **One wave at a time**: a lock prevents two waves for the same request from being sent at once.
- **Signed links**: email Accept/Decline links carry a secret signature, so they can't be forged.
- **WhatsApp signatures**: incoming webhooks are checked with your app secret.
- **Escalation happens only once** per request (no spam).

---

## 13. AI model fallback

Code: `backend/app/llm.py`.

```
Gemini 4 Hydrogen ─fail─► Gemini 4 Neon ─fail─► Gemini 3.5 Flash-Lite ─fail─► Groq Llama 3.3 ─fail─► OpenRouter free ─fail─► rules
```

- A model that hits its **rate limit** is skipped for **2 minutes**; one with any other error is skipped for **30 seconds**.
- **Photos** only go to models that support vision.
- Every decision records **which model answered**. You see it as a badge in the UI.
  "Rule fallback" means all AI providers were down at that moment.
- With **no keys at all**, the app still works end to end using the rules.

---

## 14. Settings explained

Change these on the **Settings** page. They're saved in the database.

| Setting | Default | Meaning |
| --- | --- | --- |
| **Donors per unit** | 3 | Default wave size = units still needed × this number |
| **Normal wave limit** | 3 | Waves before escalation (+2 extra allowed in emergencies) |
| **Donor reply window** | 30 min | Time a donor has to reply before counting as No Response. Halved for Critical requests, and never more than half the time left. |
| **Donation check after** | 60 min | Wait this long after a donor accepts, then ask whether the donation happened |
| **Critical if deadline within** | 2 hours | A closer deadline makes the request Critical automatically |
| **Channels** | email, whatsapp | How people are contacted |

---

## 15. WhatsApp setup (step by step)

The **free test number** can message up to **5 verified phone numbers**. That's perfect for a demo.

1. Go to https://developers.facebook.com → **My Apps** → open (or create) a *Business* app → add **WhatsApp**.
2. Open **WhatsApp → API Setup**:
   - Copy the **Phone number ID** → `WHATSAPP_PHONE_NUMBER_ID`.
   - Copy the **temporary access token** → `WHATSAPP_TOKEN`. It lasts 24 h. For a permanent token: Business Settings →
     System Users → generate a token with the `whatsapp_business_messaging` permission.
   - Under **To**, add your phone numbers and verify them with the code.
3. **App settings → Basic** → copy the **App secret** → `WHATSAPP_APP_SECRET`.
4. Your backend must be reachable on the internet: deploy it ([section 18](#18-deploy-to-google-cloud-run)),
   or for local testing use a tunnel such as `ngrok http 8000`.
   Set `BASE_API_URL` to that public URL.
5. **WhatsApp → Configuration → Webhook → Edit**:
   - Callback URL: `https://<your-backend>/api/whatsapp/webhook`
   - Verify token: the same value as `WHATSAPP_VERIFY_TOKEN` in `.env` (default `redline-verify`)
   - Click **Verify and save**, then **subscribe** to the `messages` field.
6. **Create the message template.** WhatsApp only lets a business *start* a chat with an approved template:
   **WhatsApp Manager → Message templates → Create**:
   - Name: `blood_request_alert` · Category: **Utility** · Language: **English (en)**
   - Body:
     ```
     Assalam o Alaikum {{1}}, a patient urgently needs {{2}} blood at {{3}}.
     Needed by: {{4}}.
     Can you donate? Reply Yes or No, or tell us when you can come.
     ```
   - Samples: `Ali` · `O-` · `Indus Hospital` · `Wed, 25 Nov 2026, 6:00 PM PKT`
   - Buttons → Quick reply: `Yes, I can donate` and `No, not this time`
   - Submit. Approval usually takes from a few minutes to a few hours.
7. Restart the backend. In **Settings**, WhatsApp should show **● Connected**.
8. Add your own verified number as a donor in **Donors Directory**, create a matching request, and reply from your phone.

**Rules to know:**
- The first message to a donor is always the template.
- After someone writes to you, the agents can reply freely for **24 hours**.
- If the template isn't approved yet, sends show as **failed** in Conversations. Email still works if enabled.
- Phone numbers like `0300…` are converted to `92300…` automatically.

---

## 16. Email setup

Using Gmail:

1. Turn on **2-Step Verification** on the Google account.
2. Create an **App password** (Google Account → Security → App passwords).
3. In `.env`:
   ```env
   SMTP_SERVER=smtp.gmail.com
   SMTP_PORT=465
   SMTP_USERNAME=youraddress@gmail.com
   SMTP_PASSWORD=the-16-letter-app-password
   SMTP_SENDER=youraddress@gmail.com
   ```
4. Restart the backend. In **Settings**, Email should show **● Connected**.

Without SMTP, emails are only stored in **Messages & Inbox → Email Outbox**, where their links still work.

---

## 17. MCP server

MCP lets other AI assistants use BloodLink AI as a tool. Tools available:

| Tool | What it does |
| --- | --- |
| `search_donors` | Find compatible, eligible donors near a place |
| `list_active_requests` | Open requests |
| `get_request` | Full details of one request |
| `create_blood_request` | New request (still goes through screening) |
| `send_outreach_wave` | Contact the next group of donors |
| `escalate_request` | Raise the alarm on a request |

**Local (stdio)**, e.g. for Claude Desktop or Gemini CLI. Add a server that runs this from the `backend/` folder:
```bash
uv run python -m app.mcp_server
```

**Remote (HTTP)**: set `MCP_API_KEY` in `.env`, then connect to:
```
URL:    https://<your-backend>/mcp/
Header: Authorization: Bearer <MCP_API_KEY>
```
If `MCP_API_KEY` is empty, the HTTP endpoint is disabled.

---

## 18. Deploy to Google Cloud Run

1. Install the **gcloud CLI** and log in: `gcloud auth login`, then `gcloud config set project <your-project>`.
2. Create a **Postgres** database (Neon free tier or Cloud SQL). SQLite data is lost whenever Cloud Run restarts.
3. Store secrets:
   ```bash
   echo -n "your-gemini-key" | gcloud secrets create gemini-key --data-file=-
   echo -n "long-random-string" | gcloud secrets create link-secret --data-file=-
   echo -n "postgresql://..." | gcloud secrets create db-url --data-file=-
   echo -n "whatsapp-token" | gcloud secrets create wa-token --data-file=-
   ```
4. Deploy the backend:
   ```bash
   cd backend
   gcloud run deploy bloodlink-api --source . --region asia-south1 \
     --allow-unauthenticated --min-instances 1 --no-cpu-throttling \
     --set-env-vars "NOTIFY_CHANNELS=email,whatsapp,WHATSAPP_PHONE_NUMBER_ID=<id>" \
     --set-secrets "GEMINI_API_KEY=gemini-key:latest,LINK_SIGNING_SECRET=link-secret:latest,DATABASE_URL=db-url:latest,WHATSAPP_TOKEN=wa-token:latest"
   ```
5. Copy the service URL, then set it as `BASE_API_URL`:
   ```bash
   gcloud run services update bloodlink-api --region asia-south1 \
     --update-env-vars "BASE_API_URL=https://<service-url>,FRONTEND_URL=https://<frontend-url>"
   ```
6. Seed donors once, from your computer, pointing at the cloud database:
   `DATABASE_URL="postgresql://..." uv run python scripts/reset_db.py`
7. Deploy the frontend (Cloud Run, Firebase App Hosting or Vercel) with `NEXT_PUBLIC_API_URL=https://<backend-url>`.
8. Update the WhatsApp webhook URL to the Cloud Run URL.

**Why `--min-instances 1 --no-cpu-throttling`?** The monitor loop runs inside the server, and Cloud Run would otherwise pause it.
Alternative: set `DISABLE_MONITOR=1` and create a **Cloud Scheduler** job that sends `POST https://<backend>/api/monitor/tick` every minute.

**For the Buildathon:** keep screenshots of the Cloud Run service and of your Google Cloud credits being used.

---

## 19. Tests

```bash
cd backend
uv run pytest -q
```

12 end-to-end tests. They need no keys, no email and no WhatsApp. They cover:
- input validation (bad blood group, deadline in the past)
- screening → Active → Wave 1 (correct size, recent donors excluded, WhatsApp template sent)
- suspicious request held → operator approves
- signed email links (a forged link is rejected, answering twice is blocked)
- WhatsApp free-text reply using the rule fallback
- monitor review → wave 2 with no repeated donors
- verification sent only once; donation count updated; expiry
- MCP endpoint rejects calls without a key and lists tools with one
- **Gemini fails → Groq answers**, and the Coordinator really calls its `wait_and_review` tool
- the Donor Reply Agent records "maybe at 6 PM"
- the Intake Agent creates a request from chat, taking the email from the session (not trusted from the AI)

---

## 20. Demo script for judges

About 5 minutes:

1. **Home page → Chat**: `2 bottle O- chahiye Indus Hospital, aaj raat 9 baje tak, patient Ahmed`. Or upload a slip photo.
2. Click **Track Live Link**. Show the screening result "looks genuine", Wave 1, and **Agent Decisions** with the **Gemini** badge.
3. **Messages & Inbox → WhatsApp → Test as a donor**: use a donor phone from Wave 1, type `office ke baad 6 baje aa sakta hoon` →
   the donor shows **Maybe · Can come 6:00 PM**.
4. Type `haan aa jaunga` from another donor → **Accepted**; the progress bar moves; the family gets an email.
5. Create a request for **8 units** at an unknown hospital → it goes to **Under Review**. Show **Approve / Reject**.
6. **Settings**: show the channel toggles and the **Gemini → Groq → OpenRouter → rules** chain.
7. Optional: reply from a real phone on WhatsApp.

---

## 21. API reference

Full interactive docs: http://localhost:8000/docs

| Method & path | Purpose |
| --- | --- |
| `GET /health` | Status, time, WhatsApp live, number of AI providers |
| `GET /api/dashboard` | KPIs and charts |
| `POST /api/requests?email=` | Create a request |
| `GET /api/requests` | List (filters: hospital, blood_group, status) |
| `GET /api/requests/{id}` | Detail: timeline, waves, AI decisions, messages |
| `POST /api/requests/{id}/wave` | Send the next wave now |
| `POST /api/requests/{id}/approve` | Approve a request under review |
| `POST /api/requests/{id}/cancel` | Cancel / reject |
| `POST /api/requests/{id}/fulfill` | Mark fulfilled |
| `POST /api/requests/{id}/escalate` | Escalate |
| `GET/POST /api/donors`, `PUT /api/donors/{id}` | Donors |
| `GET/PUT /api/settings` | Settings |
| `POST /api/chat` | Intake Agent chat (`message`, `email`, `sessionId`, `image`) |
| `GET /api/notifications` | System alerts |
| `GET /api/notifications/emails` | Email outbox |
| `GET /api/notifications/whatsapp`, `GET /api/messages` | Conversations |
| `GET /api/ai-logs` | All agent decisions |
| `GET /api/interactions/outreach-response` | Signed Accept/Decline link from email |
| `GET /api/interactions/verification-response` | Signed "did the donation happen?" link |
| `GET/POST /api/donor-reply/{outreach_id}` | Donor reply page |
| `GET/POST /api/whatsapp/webhook` | Meta webhook (verify + incoming messages) |
| `POST /api/whatsapp/simulate` | Test message (disabled when WhatsApp is live) |
| `POST /api/monitor/tick` | Run one monitor cycle (for Cloud Scheduler) |
| `/mcp/` | MCP server (bearer key) |

---

## 22. Troubleshooting

| Problem | Fix |
| --- | --- |
| Agent decisions show **Rule fallback** | No AI key, or all keys are out of quota. Check `.env` and Settings → AI chain. Wait a few minutes or add another provider. |
| Chat says "AI is busy, use the form" | Same as above. The form always works. |
| Frontend shows no data | Is the backend running on port 8000? If it's elsewhere, set `NEXT_PUBLIC_API_URL`. |
| No donors contacted | No compatible, eligible donors in the database (check blood group, the 90-day rule, availability). The Coordinator escalates. |
| Request stuck in **Under Review** | An operator must click Approve or Reject on the request. |
| WhatsApp sends show **failed** | Template not approved, token expired (the temporary one lasts 24 h), or the recipient isn't verified on the test number. Hover over "failed" to see the error. |
| Webhook verification fails in Meta | The verify token must match `WHATSAPP_VERIFY_TOKEN` exactly, and the URL must be public HTTPS. |
| Incoming WhatsApp ignored | You must subscribe to the `messages` field. If `WHATSAPP_APP_SECRET` is wrong, signatures fail. |
| Emails not arriving | Use a Gmail **App password**, not your normal password. Check spam. |
| Email links say expired / forbidden | `LINK_SIGNING_SECRET` changed after the email was sent, or `BASE_API_URL` is wrong. |
| "Test as a donor" returns an error | It's disabled when real WhatsApp is configured. Use your phone instead. |
| Cloud Run: follow-up waves never happen | Use `--min-instances 1 --no-cpu-throttling`, or Cloud Scheduler with `/api/monitor/tick`. |
| Data disappears on Cloud Run | You're on SQLite. Use Postgres in `DATABASE_URL`. |

---

## 23. Known limits

- The operator dashboard and API have **no login yet**. Protect them (e.g. Cloud Run IAP) before real use.
- The WhatsApp test number reaches only 5 verified numbers. Going public needs Meta business verification.
- Donor and hospital locations use approximate Karachi area centres, not exact addresses.
- The monitor runs inside one server process. Run a single backend instance, or use Cloud Scheduler.
