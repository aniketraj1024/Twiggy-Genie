"""Settings, read once from environment variables."""
import os

DATABASE_URL = os.environ.get("DATABASE_URL", "")
ROAD_FACTOR = float(os.environ.get("ROAD_FACTOR", "1.3"))
SPEED_KMPH = float(os.environ.get("SPEED_KMPH", "25"))
TOKEN_TTL_DAYS = int(os.environ.get("TOKEN_TTL_DAYS", "7"))
