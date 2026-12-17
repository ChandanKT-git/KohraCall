"""EventBridge Scheduler target: refresh corridor fog, re-check watched trips, SNS on worsening.

TODO(backend): cascade-only recheck (no LLM) + conditional-put alert dedup.
"""


def handler(event, context):
    return {"checked": 0}
