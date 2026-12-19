"""Load project paths and translation settings from the environment."""

import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / ".env")

INPUT_DIR = PROJECT_ROOT / "input"
OUTPUT_DIR = PROJECT_ROOT / "output"
DATA_DIR = PROJECT_ROOT / "data"
FONT_PATH = PROJECT_ROOT / "fonts" / "Vazirmatn-Regular.ttf"
DB_PATH = DATA_DIR / "translations.sqlite3"

API_KEY = os.getenv("GAPGPT_API_KEY", "")
BASE_URL = os.getenv(
    "GAPGPT_BASE_URL",
    "https://api.gapgpt.ir/v1",
).rstrip("/")
MODEL = os.getenv(
    "GAPGPT_MODEL",
    "gapgpt-deepseek-v4.1-flash",
)

# Change this value when translation behavior or chunking strategy changes.
PIPELINE_VERSION = "2"

MAX_CHUNK_CHARS = 1800
CONTEXT_CHARS = 500

CONNECT_TIMEOUT_SECONDS = 20
READ_TIMEOUT_SECONDS = 300
REQUEST_TIMEOUT_SECONDS = (
    CONNECT_TIMEOUT_SECONDS,
    READ_TIMEOUT_SECONDS,
)

MAX_RETRIES = 2


def ensure_directories() -> None:
    """Create the runtime directories required before processing a PDF."""
    for directory in (
        INPUT_DIR,
        OUTPUT_DIR,
        DATA_DIR,
        FONT_PATH.parent,
    ):
        directory.mkdir(parents=True, exist_ok=True)
