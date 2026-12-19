"""Amazon Polly (Kajal, neural) en-IN + hi-IN briefings stored in S3.

``synthesize`` writes ``audio/<briefing_id>/en.mp3`` and ``hi.mp3`` into the private
AUDIO_BUCKET and returns those S3 keys for DynamoDB. ``presign_audio_urls`` turns
stored keys into 1-hour presigned GET URLs at API response time.
"""

from __future__ import annotations

import os
from typing import Any

import boto3
from botocore.config import Config

VOICE_ID = "Kajal"
ENGINE = "neural"
OUTPUT_FORMAT = "mp3"
LANGUAGES: dict[str, str] = {"en": "en-IN", "hi": "hi-IN"}
PRESIGN_EXPIRES_SECONDS = 3600
CONTENT_TYPE = "audio/mpeg"

_CLIENTS: dict[str, Any] = {}


def _client(service: str):
    if service not in _CLIENTS:
        if service == "s3":
            _CLIENTS[service] = boto3.client(
                service, config=Config(signature_version="s3v4")
            )
        else:
            _CLIENTS[service] = boto3.client(service)
    return _CLIENTS[service]


def _polly():
    return _client("polly")


def _s3():
    return _client("s3")


def _audio_bucket() -> str:
    bucket = os.environ.get("AUDIO_BUCKET", "")
    if not bucket:
        raise RuntimeError("AUDIO_BUCKET environment variable is not set")
    return bucket


def audio_key(briefing_id: str, language: str) -> str:
    return f"audio/{briefing_id}/{language}.mp3"


def synthesize(briefing_id: str, script_en: str, script_hi: str) -> dict[str, str]:
    """Synthesize both languages with Polly and upload MP3s; return S3 keys."""
    bucket = _audio_bucket()
    if not script_en.strip() or not script_hi.strip():
        raise ValueError("Both English and Hindi scripts are required for synthesis")

    polly = _polly()
    s3 = _s3()
    keys: dict[str, str] = {}
    for language, text in (("en", script_en), ("hi", script_hi)):
        response = polly.synthesize_speech(
            Engine=ENGINE,
            VoiceId=VOICE_ID,
            OutputFormat=OUTPUT_FORMAT,
            LanguageCode=LANGUAGES[language],
            Text=text,
        )
        audio_bytes = response["AudioStream"].read()
        key = audio_key(briefing_id, language)
        s3.put_object(
            Bucket=bucket,
            Key=key,
            Body=audio_bytes,
            ContentType=CONTENT_TYPE,
        )
        keys[language] = key
    return keys


def presign_audio_urls(audio_keys: dict[str, str] | None) -> dict[str, str]:
    """Return fresh 1-hour presigned GET URLs for stored audio keys."""
    if not audio_keys:
        return {}
    bucket = _audio_bucket()
    s3 = _s3()
    urls: dict[str, str] = {}
    for language in ("en", "hi"):
        key = audio_keys.get(language)
        if not key:
            continue
        urls[language] = s3.generate_presigned_url(
            "get_object",
            Params={"Bucket": bucket, "Key": key},
            ExpiresIn=PRESIGN_EXPIRES_SECONDS,
        )
    return urls
