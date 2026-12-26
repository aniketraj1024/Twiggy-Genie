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
