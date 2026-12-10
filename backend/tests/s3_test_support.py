from contextlib import contextmanager

from django.test import override_settings
from moto import mock_aws

from portal import upload_storage


@contextmanager
def mock_upload_bucket():
    with mock_aws(), override_settings(UPLOAD_S3_BUCKET="portal-test-uploads", UPLOAD_S3_REGION="us-east-1"):
        upload_storage.client.cache_clear()
        s3 = upload_storage.client("us-east-1")
        s3.create_bucket(Bucket="portal-test-uploads")
        try:
            yield s3
        finally:
            upload_storage.client.cache_clear()
