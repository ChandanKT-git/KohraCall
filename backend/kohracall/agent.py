"""Strands agent: picks tools, explains the cascade, writes the bilingual script.

TODO(backend): define @tool wrappers over cascade/fog/store, system prompt,
Briefing structured output, and the template fallback when Bedrock fails.
"""

import os

MODEL_ID = os.environ.get("MODEL_ID", "")


def run_briefing(briefing_id: str, request: dict) -> dict:
    """Run the agent for one briefing and return verdict + scripts."""
    raise NotImplementedError
