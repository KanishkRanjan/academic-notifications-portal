"""The private S3 object store used by web requests and the scanner."""

import base64
from functools import lru_cache
from hashlib import sha256
import logging

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError, HTTPClientError
from django.conf import settings
from django.core.exceptions import ValidationError

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def client(region):
    return boto3.session.Session().client(
        "s3",
        region_name=region,
        config=Config(
            connect_timeout=3,
            read_timeout=10,
            retries={"mode": "standard", "total_max_attempts": 3},
            ignore_configured_endpoint_urls=True,
        ),
    )


def reason(error):
    """The kind of error, without its text, which can name the bucket, account or key."""
    code = error.response.get("Error", {}).get("Code") if isinstance(error, ClientError) else None
    return f"{type(error).__name__} {code}" if code else type(error).__name__


def object_params(upload):
    if not settings.UPLOAD_S3_BUCKET:
        raise ValidationError("File storage is not configured. Contact support.")
    return {"Bucket": settings.UPLOAD_S3_BUCKET, "Key": f"uploads/{upload.pk}"}


def put(upload, data):
    params = object_params(upload)
    try:
        client(settings.UPLOAD_S3_REGION).put_object(
            **params,
            Body=data,
            ContentType=upload.mime,
            ContentLength=len(data),
            ChecksumSHA256=base64.b64encode(sha256(data).digest()).decode("ascii"),
            IfNoneMatch="*",
        )
    except (BotoCoreError, ClientError) as error:
        if reason(error) == "ClientError PreconditionFailed":
            return  # The key is new, so an earlier try stored this file and only its answer got lost.
        logger.warning("S3 upload failed for upload %s: %s", upload.pk, reason(error))
        if isinstance(error, HTTPClientError):
            delete(upload)  # The answer never came, so the file may be there.
        raise ValidationError("File storage is unavailable. Try again later.") from None


class Unavailable(ValidationError):
    """The storage did not answer. The file may well be there the next time."""


def read(upload, limit):
    params = object_params(upload)
    try:
        response = client(settings.UPLOAD_S3_REGION).get_object(**params)
        with response["Body"] as body:
            if response["ContentLength"] != upload.size:
                raise ValidationError("Stored file integrity check failed. Contact support.")
            return body.read(limit)
    except (BotoCoreError, ClientError) as error:
        logger.warning("S3 read failed for upload %s: %s", upload.pk, reason(error))
        response = getattr(error, "response", None) or {}
        gone = response.get("ResponseMetadata", {}).get("HTTPStatusCode") == 404
        kind = ValidationError if gone else Unavailable
        raise kind("Stored file is unavailable. Contact support.") from None


def delete(upload):
    """Whether the stored file is gone."""
    try:
        client(settings.UPLOAD_S3_REGION).delete_object(**object_params(upload))
        return True
    except (BotoCoreError, ClientError) as error:
        logger.warning("Could not remove S3 upload %s: %s", upload.pk, reason(error))
        return False
