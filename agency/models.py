"""The model every agent uses, configured in one place."""

from agents import ModelSettings
from agents.extensions.models.litellm_model import LitellmModel

MODEL_NAME = "vertex_ai/gemini-3.5-flash-lite"


def gemini() -> LitellmModel:
    # LiteLLM routes the call to Gemini on Vertex AI. api_key is unused:
    # Vertex authenticates with your gcloud credentials.
    return LitellmModel(model=MODEL_NAME, api_key="unused")


# num_retries: LiteLLM retries a failed call (Vertex sometimes returns a 500 or 429 for a moment)
# with backoff, instead of failing the whole run.
GEMINI_SETTINGS = ModelSettings(extra_args={"vertex_location": "global", "num_retries": 3})
