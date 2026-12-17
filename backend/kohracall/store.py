"""DynamoDB single-table access. Key layout lives in the implementation plan.

TODO(backend): put/get briefing meta, append steps, fog cache, watches, alert dedup.
"""

import os

TABLE_NAME = os.environ.get("TABLE_NAME", "")


def create_briefing(briefing_id: str, request: dict) -> None:
    raise NotImplementedError


def append_step(briefing_id: str, step: dict) -> None:
    raise NotImplementedError


def get_briefing(briefing_id: str) -> dict | None:
    raise NotImplementedError
