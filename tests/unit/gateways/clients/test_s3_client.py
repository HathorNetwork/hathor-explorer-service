import json
import os
import subprocess
import sys
from io import BytesIO
from unittest.mock import patch

from botocore.response import StreamingBody
from botocore.stub import Stubber
from pytest import mark

from gateways.clients.s3_client import S3Client
from tests.fixtures.metadata_factory import TokenMetadataFactory


class TestS3Client:
    @patch("gateways.clients.s3_client.S3_ENDPOINT", "http://lambda.invoke.endpoint")
    def test_load_file(self):
        s3_client = S3Client()

        stubber = Stubber(s3_client.client)

        s3_expected_params = {"Bucket": "head", "Key": "c-minor"}

        file = json.dumps(TokenMetadataFactory())
        s3_response = {"Body": StreamingBody(BytesIO(file.encode()), len(file))}
        stubber.add_response("get_object", s3_response, s3_expected_params)
        stubber.activate()

        result = s3_client.load_file("head", "c-minor")

        assert result == file

    @patch("gateways.clients.s3_client.S3_ENDPOINT", None)
    def test_load_file_error(self):
        s3_client = S3Client()

        stubber = Stubber(s3_client.client)

        s3_expected_params = {"Bucket": "kicked", "Key": "broken"}

        stubber.add_client_error(
            "get_object", "NoSuchKey", expected_params=s3_expected_params
        )
        stubber.activate()

        result = s3_client.load_file("kicked", "broken")

        assert result is None

    @patch("gateways.clients.s3_client.S3_ENDPOINT", "http://lambda.invoke.endpoint")
    def test_load_file_bytes(self):
        s3_client = S3Client()

        stubber = Stubber(s3_client.client)

        raw_bytes = b"\x89PNG\r\n\x1a\n"
        s3_expected_params = {"Bucket": "head", "Key": "icons/token.png"}
        s3_response = {"Body": StreamingBody(BytesIO(raw_bytes), len(raw_bytes))}
        stubber.add_response("get_object", s3_response, s3_expected_params)
        stubber.activate()

        result = s3_client.load_file_bytes("head", "icons/token.png")

        assert result == raw_bytes

    @patch("gateways.clients.s3_client.S3_ENDPOINT", None)
    def test_load_file_bytes_error(self):
        s3_client = S3Client()

        stubber = Stubber(s3_client.client)

        s3_expected_params = {"Bucket": "head", "Key": "icons/missing.png"}
        stubber.add_client_error(
            "get_object", "NoSuchKey", expected_params=s3_expected_params
        )
        stubber.activate()

        result = s3_client.load_file_bytes("head", "icons/missing.png")

        assert result is None

    @patch("gateways.clients.s3_client.S3_ENDPOINT", None)
    def test_reuses_boto3_client_across_instances(self):
        # Warm Lambda invocations must not build a new boto3 client each time.
        assert S3Client().client is S3Client().client

    def test_builds_one_boto3_client_per_endpoint(self):
        with patch("gateways.clients.s3_client.S3_ENDPOINT", None):
            default_client = S3Client().client
        with patch("gateways.clients.s3_client.S3_ENDPOINT", "http://s3.local"):
            custom_client = S3Client().client

        assert default_client is not custom_client
        assert custom_client.meta.endpoint_url == "http://s3.local"

    def test_has_short_timeouts(self):
        config = S3Client().client.meta.config

        assert config.connect_timeout == 2
        assert config.read_timeout == 5
        assert config.retries["total_max_attempts"] == 3

    @mark.parametrize("unsigned", [True, False])
    def test_unsigned_is_opt_in(self, unsigned):
        # The config is read when the modules are imported, so use a new process
        code = (
            "from botocore import UNSIGNED;"
            "from gateways.clients.s3_client import S3Client;"
            "config = S3Client().client.meta.config;"
            "print(config.signature_version is UNSIGNED)"
        )
        env = {**os.environ, "S3_UNSIGNED": str(unsigned)}
        result = subprocess.run(
            [sys.executable, "-c", code], env=env, capture_output=True, text=True
        )

        assert result.stdout.strip() == str(unsigned), result.stderr
