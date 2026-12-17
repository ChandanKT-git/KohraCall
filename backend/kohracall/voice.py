"""Amazon Polly (Kajal, neural) en-IN + hi-IN briefings stored in S3.

TODO(backend): synthesize both languages, upload, return presigned URLs.
"""

import os

AUDIO_BUCKET = os.environ.get("AUDIO_BUCKET", "")
VOICE_ID = "Kajal"


def synthesize(briefing_id: str, script_en: str, script_hi: str) -> dict[str, str]:
    """Return {"en": url, "hi": url}."""
    raise NotImplementedError
