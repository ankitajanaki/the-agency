"""Customer Researcher (WS3): hybrid search + reranking over the customer research corpus."""

from .researcher import infer_filters, research
from .schema import AgentResponse, Filters

__all__ = ["research", "infer_filters", "AgentResponse", "Filters"]
