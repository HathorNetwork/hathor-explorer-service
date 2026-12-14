from typing import Union

from botocore import UNSIGNED
from botocore.config import Config

from common.configuration import S3_ENDPOINT, S3_UNSIGNED
from gateways.clients.boto3_client import get_boto3_client

# The botocore defaults (60 seconds to connect and 60 to read, 5 attempts) can hold a
# request for minutes. The files are small, so a slow answer means that S3 has a problem.
S3_CONFIG = Config(
    connect_timeout=2,
    read_timeout=5,
    retries={"total_max_attempts": 3},
    signature_version=UNSIGNED if S3_UNSIGNED else None,
)


class S3Client:
    """This is an abstraction for boto3 s3 client"""

    def __init__(self) -> None:
        self.client = get_boto3_client("s3", S3_ENDPOINT, S3_CONFIG)

    def load_file(self, bucket: str, file: str) -> Union[str, None]:
        """Loads contents from a file from s3 bucket

        :param bucket: bucket name
        :type bucket: str
        :param file: file path
        :type file: str
        :return: the result body
        :rtype: str
        """
        try:
            response = self.client.get_object(Bucket=bucket, Key=file)
            return response["Body"].read().decode()
        except self.client.exceptions.NoSuchKey:
            # TODO: Add log here
            return None

    def load_file_bytes(self, bucket: str, file: str) -> Union[bytes, None]:
        """Loads raw bytes from a file in s3 bucket (for binary files such as images)

        :param bucket: bucket name
        :type bucket: str
        :param file: file path
        :type file: str
        :return: the raw file bytes or None if not found
        :rtype: bytes | None
        """
        try:
            response = self.client.get_object(Bucket=bucket, Key=file)
            return response["Body"].read()
        except self.client.exceptions.NoSuchKey:
            return None

    def upload_file(self, bucket: str, file: str, content: str) -> dict:
        """Writes a string to a file in the storage.

        :param bucket: bucket name
        :type bucket: str
        :param file: file path
        :type file: str
        :param content: The stringified JSON content
        :type content: str

        :return: the S3 upload metadata
        :rtype: dict
        """
        response = self.client.put_object(
            Body=content.encode(),
            Bucket=bucket,
            Key=file,
            ContentType="application/json",
        )
        return response
