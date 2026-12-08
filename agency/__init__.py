"""The Agency: a multi-agent marketing assistant for MarketMind Coffee."""

from agents import set_tracing_disabled

# Traces upload to OpenAI by default, which needs an OpenAI key. We're on Gemini.
# Turn this back on (with Langfuse as the exporter) when adding observability.
set_tracing_disabled(True)
