"""All settings in one place. Everything comes from environment variables (.env).

See backend/.env.example for a filled-in example.
"""
import json
import os

from dotenv import load_dotenv

load_dotenv()


def _list(name: str, default: str) -> list[str]:
    return [x.strip() for x in os.getenv(name, default).split(",") if x.strip()]


# --- URLs ------------------------------------------------------------------
BASE_API_URL = os.getenv("BASE_API_URL", "http://localhost:8000").rstrip("/")   # public backend URL
FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:3000").rstrip("/")   # public frontend URL
DATABASE_URL = (os.getenv("DATABASE_URL") or os.getenv("POSTGRES_URL") or "sqlite:///./blood_donation.db").strip()
if DATABASE_URL.startswith("postgres://"):   # Neon/Vercel style; SQLAlchemy needs "postgresql://"
    DATABASE_URL = "postgresql://" + DATABASE_URL[len("postgres://"):]

# Signs the links inside emails so nobody can answer on a donor's behalf.
LINK_SIGNING_SECRET = os.getenv("LINK_SIGNING_SECRET", "")
if not LINK_SIGNING_SECRET:
    print("WARNING: LINK_SIGNING_SECRET is not set; using an insecure development secret.")
    LINK_SIGNING_SECRET = "dev-insecure-link-secret"

# --- Admin authentication ----------------------------------------------------
ADMIN_EMAIL = os.getenv("ADMIN_EMAIL", "").strip()
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "")
AUTH_SECRET = os.getenv("AUTH_SECRET", "") or LINK_SIGNING_SECRET

# --- Notification channels ---------------------------------------------------
# Default for the "preferred channels" setting (editable later on the Settings page).
# Any of: email, whatsapp   e.g. NOTIFY_CHANNELS=email,whatsapp
NOTIFY_CHANNELS = _list("NOTIFY_CHANNELS", "email,whatsapp")

# --- Email (SMTP). Without credentials, emails go to an in-memory mock inbox.
SMTP_SERVER = os.getenv("SMTP_SERVER", "smtp.gmail.com")
SMTP_PORT = int(os.getenv("SMTP_PORT", "465"))
SMTP_USERNAME = os.getenv("SMTP_USERNAME", "")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
SMTP_SENDER = os.getenv("SMTP_SENDER", SMTP_USERNAME)

# --- WhatsApp Cloud API (Meta). Without a token, messages are simulated.
WHATSAPP_TOKEN = os.getenv("WHATSAPP_TOKEN", "")
WHATSAPP_PHONE_NUMBER_ID = os.getenv("WHATSAPP_PHONE_NUMBER_ID", "")
WHATSAPP_VERIFY_TOKEN = os.getenv("WHATSAPP_VERIFY_TOKEN", "redline-verify")   # you choose it; paste the same in Meta
WHATSAPP_APP_SECRET = os.getenv("WHATSAPP_APP_SECRET", "")                     # verifies webhook signatures
WHATSAPP_TEMPLATE_NAME = os.getenv("WHATSAPP_TEMPLATE_NAME", "blood_request_alert")
WHATSAPP_TEMPLATE_LANG = os.getenv("WHATSAPP_TEMPLATE_LANG", "en")
WHATSAPP_API_VERSION = os.getenv("WHATSAPP_API_VERSION", "v21.0")

# --- MCP server over HTTP (<BASE_API_URL>/mcp/). Disabled unless a key is set.
# Clients must send:  Authorization: Bearer <MCP_API_KEY>
MCP_API_KEY = os.getenv("MCP_API_KEY", "")

# --- Autonomous monitor --------------------------------------------------------
MONITOR_INTERVAL_SECONDS = int(os.getenv("MONITOR_INTERVAL_SECONDS", "60"))
DISABLE_MONITOR = os.getenv("DISABLE_MONITOR", "").lower() in ("1", "true", "yes")


# --- LLM providers (tried in order until one answers) --------------------------
#
# Option A (easiest): just set the keys you have. Order = Gemini, Groq, OpenRouter.
#   GEMINI_API_KEY=...      GEMINI_MODELS=gemini-4-hydrogen,gemini-4-neon,gemini-3.5-flash-lite
#   GROQ_API_KEY=...        GROQ_MODELS=llama-3.3-70b-versatile
#   OPENROUTER_API_KEY=...  OPENROUTER_MODELS=meta-llama/llama-3.3-70b-instruct:free
#
# Option B (full control): a JSON array. Any OpenAI-compatible server works via "base_url".
#   LLM_PROVIDERS='[
#     {"model": "gemini/gemini-4-hydrogen", "api_key": "...", "vision": true},
#     {"model": "groq/llama-3.3-70b-versatile", "api_key": "..."},
#     {"model": "openai/my-model", "base_url": "https://my-server/v1", "api_key": "..."}
#   ]'
#
# "model" uses LiteLLM naming: <provider>/<model-name>.
# "vision": true marks models that can read photos (requisition slips).

def _providers_from_keys() -> list[dict]:
    providers = []
    gemini_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if gemini_key:
        for m in _list("GEMINI_MODELS", "gemini-4-hydrogen,gemini-4-neon,gemini-3.5-flash-lite"):
            providers.append({"model": f"gemini/{m}", "api_key": gemini_key, "vision": True})
    if os.getenv("GROQ_API_KEY"):
        for m in _list("GROQ_MODELS", "llama-3.3-70b-versatile"):
            providers.append({"model": f"groq/{m}", "api_key": os.getenv("GROQ_API_KEY")})
    if os.getenv("OPENROUTER_API_KEY"):
        for m in _list("OPENROUTER_MODELS", "meta-llama/llama-3.3-70b-instruct:free"):
            providers.append({"model": f"openrouter/{m}", "api_key": os.getenv("OPENROUTER_API_KEY")})
    return providers


def load_llm_providers() -> list[dict]:
    raw = os.getenv("LLM_PROVIDERS", "").strip()
    if raw:
        providers = json.loads(raw)
        if not isinstance(providers, list):
            raise ValueError("LLM_PROVIDERS must be a JSON array")
        return providers
    return _providers_from_keys()


LLM_PROVIDERS = load_llm_providers()
if not LLM_PROVIDERS:
    print("WARNING: no LLM provider configured. Agents will use their rule-based fallbacks.")
