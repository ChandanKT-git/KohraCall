"""API Gateway HTTP API handler: GET /trains, POST /briefings, GET /briefings/{id}.

TODO(backend): route, validate with kohracall.models, invoke worker async.
"""

import json


def _response(status: int, body: dict) -> dict:
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body),
    }


def handler(event, context):
    route = event.get("routeKey", "")
    return _response(501, {"error": f"not implemented: {route}"})
