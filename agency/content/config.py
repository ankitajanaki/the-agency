"""Settings for the Content Studio, all overridable with environment variables.

Uses the same Vertex AI setup as the Customer Researcher (Application Default Credentials):
    gcloud auth application-default login
    gcloud config set project <your-project>      (or set GOOGLE_CLOUD_PROJECT)
"""

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data"
BRAND_DIR = DATA_DIR / "brand"
EVENTS_PATH = DATA_DIR / "events.json"
CONTENT_DIR = DATA_DIR / "content"            # runtime output, git-ignored (see data/content/.gitignore)
RUNS_DIR = CONTENT_DIR / "runs"               # every studio run, so drafts can be approved later
SCHEDULED_PATH = CONTENT_DIR / "scheduled.jsonl"  # posts a person approved (status "scheduled")
CACHE_DIR = CONTENT_DIR / "cache"             # model-call cache, so eval reruns are free

LLM_MODEL = os.getenv("CONTENT_LLM_MODEL", "gemini-3.5-flash-lite")
LLM_LOCATION = os.getenv("CONTENT_LLM_LOCATION", "global")
JUDGE_MODEL = os.getenv("CONTENT_JUDGE_MODEL", LLM_MODEL)  # eval only; set a stronger model if you have one
GENERATOR_TEMPERATURE = float(os.getenv("CONTENT_GENERATOR_TEMPERATURE", "0.9"))
USE_CACHE = os.getenv("CONTENT_CACHE", "1") != "0"

N_DRAFTS = int(os.getenv("CONTENT_N_DRAFTS", "3"))
MAX_REVISIONS = int(os.getenv("CONTENT_MAX_REVISIONS", "3"))  # critic/revise rounds after the first draft
PASS_SCORE = int(os.getenv("CONTENT_PASS_SCORE", "4"))        # every rubric item must reach this

# Start/end times by event type. events.json has dates only; compliance rule 8 says events end at 11pm.
EVENT_TIMES = {
    "dj_night": ("8pm", "11pm"),
    "vinyl_session": ("2pm", "5pm"),
    "opening_party": ("12pm", "11pm"),
    "pop_up": ("11am", "4pm"),
}
