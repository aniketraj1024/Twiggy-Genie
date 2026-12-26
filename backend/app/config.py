"""Settings, read once from environment variables."""
import os

DATABASE_URL = os.environ.get("DATABASE_URL", "")
ROAD_FACTOR = float(os.environ.get("ROAD_FACTOR", "1.3"))
SPEED_KMPH = float(os.environ.get("SPEED_KMPH", "25"))
TOKEN_TTL_DAYS = int(os.environ.get("TOKEN_TTL_DAYS", "7"))

# preview_order's confirmation id is valid this long
CONFIRMATION_TTL_MINUTES = int(os.environ.get("CONFIRMATION_TTL_MINUTES", "10"))
# Totals strictly above this need a second explicit confirmation
SECOND_CONFIRMATION_ABOVE = 2000
# Order simulator: how many simulated minutes pass per real minute
SIMULATION_SPEED = float(os.environ.get("SIMULATION_SPEED", "5"))

# ---------- Genie ----------
# Tried in order. A model that is missing or out of quota is skipped for a while.
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
GEMINI_BASE_URL = os.environ.get("GEMINI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai")
GEMINI_MODELS = os.environ.get(
    "GEMINI_MODELS", "gemini-3.8-flash,gemini-3.6-flash,gemini-3.5-flash-lite,gemini-3.1-flash-lite")
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "").strip()
GROQ_BASE_URL = os.environ.get("GROQ_BASE_URL", "https://api.groq.com/openai/v1")
GROQ_MODELS = os.environ.get("GROQ_MODELS", "openai/gpt-oss-120b,openai/gpt-oss-20b")
# Genie reaches our own MCP endpoint over HTTP, like any other client
MCP_URL = os.environ.get("MCP_URL", f"http://127.0.0.1:{os.environ.get('PORT', '8000')}/mcp")
