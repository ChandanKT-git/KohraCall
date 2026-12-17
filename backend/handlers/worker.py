"""Async worker: runs the agent, Polly, writes the result. Invoked by the api Lambda.

TODO(backend): call kohracall.agent.run_briefing and kohracall.voice.synthesize.
"""


def handler(event, context):
    raise NotImplementedError(f"worker not implemented: {event.get('briefingId')}")
