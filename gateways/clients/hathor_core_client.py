import asyncio
import json
import math
from time import monotonic
from typing import Any, Dict, Optional, Tuple
from urllib import parse

import aiohttp
import requests

from common.configuration import HATHOR_CORE_URL
from common.errors import HathorCoreTimeout
from common.logging import get_logger

logger = get_logger()

ADDRESS_BALANCE_ENDPOINT = "/v1a/thin_wallet/address_balance"
ADDRESS_SEARCH_ENDPOINT = "/v1a/thin_wallet/address_search"
DASHBOARD_TX_ENDPOINT = "/v1a/dashboard_tx"
DECODE_TX_ENDPOINT = "/v1a/decode_tx"
PUSH_TX_ENDPOINT = "/v1a/push_tx"
GRAPHVIZ_DOT_NEIGHBORS_ENDPOINT = "/v1a/graphviz/neighbours.dot/"
NC_STATE_ENDPOINT = "/v1a/nano_contract/state"
NC_HISTORY_ENDPOINT = "/v1a/nano_contract/history"
NC_BLUEPRINT_INFORMATION_ENDPOINT = "/v1a/nano_contract/blueprint/info"
NC_BLUEPRINT_SOURCE_CODE_ENDPOINT = "/v1a/nano_contract/blueprint/source"
NC_BUILTIN_BLUEPRINTS_ENDPOINT = "/v1a/nano_contract/blueprint/builtin"
NC_ON_CHAIN_BLUEPRINTS_ENDPOINT = "/v1a/nano_contract/blueprint/on_chain"
NC_CREATION_LIST_ENDPOINT = "/v1a/nano_contract/creation/"
NC_EXECUTION_LOGS_ENDPOINT = "/v1a/nano_contract/logs"
STATUS_ENDPOINT = "/v1a/status"
TOKEN_ENDPOINT = "/v1a/thin_wallet/token"
TOKEN_HISTORY_ENDPOINT = "/v1a/thin_wallet/token_history"
TRANSACTION_ENDPOINT = "/v1a/transaction"
TX_ACC_WEIGHT_ENDPOINT = "/v1a/transaction_acc_weight"
VERSION_ENDPOINT = "/v1a/version"
FEATURE_ENDPOINT = "/v1a/feature"
HEALTH_ENDPOINT = "/v1a/health"


class HathorCoreAsyncClient:
    DEFAULT_TIMEOUT = 60  # seconds
    MAX_RETRIES = 2
    RETRY_DELAY = 1.0  # seconds between retries
    # A retry only starts when at least this much of the budget is left after the delay
    MIN_RETRY_ATTEMPT_TIME = 1.0  # seconds
    RETRYABLE_STATUS_CODES = frozenset({502, 503, 504})

    def __init__(self, url: Optional[str] = None) -> None:
        """Client to make async requests

        :param url: url where the requests will be made, defaults to config `hathor_core_url`
        :type url: str, optional
        """
        self.url = url or HATHOR_CORE_URL
        self.log = logger.new(client="async")

    async def get(
        self,
        path: str,
        params: Optional[dict] = None,
        timeout: Optional[float] = None,
        content_type: Optional[str] = "application/json",
        retry: bool = True,
    ) -> Dict[Any, Any]:
        """Make a get request async

        :param path: path to be requested
        :type path: str
        :param params: params to be sent
        :type params: Optional[dict]
        :param timeout: total time budget in seconds for the request, retries and the
            delays between them included. Each attempt only gets the time that is left,
            and a retry is skipped when it would not fit in the budget.
        :type timeout: Optional[float]
        :param retry: whether to retry on transient gateway errors (502/503/504).
            Disable it for endpoints where such a status is a legitimate answer
            rather than a transient gateway failure (e.g. the health endpoint,
            which returns 503 when the fullnode is unhealthy).
        :type retry: bool
        """
        url = parse.urljoin(self.url, path)

        if not timeout:
            timeout = self.DEFAULT_TIMEOUT

        max_retries = self.MAX_RETRIES if retry else 0
        start = monotonic()
        deadline = start + timeout
        # The last retryable error response, as (status, body)
        last_error: Optional[Tuple[int, str]] = None

        try:
            async with aiohttp.ClientSession() as session:
                for attempt in range(max_retries + 1):
                    # aiohttp treats a total <= 0 as "no timeout", so never pass one.
                    # ceil_threshold=inf stops aiohttp from rounding the deadline up
                    # to the next second, which would let the attempt overrun the budget.
                    attempt_timeout = aiohttp.ClientTimeout(
                        total=max(deadline - monotonic(), 0.001),
                        ceil_threshold=math.inf,
                    )
                    try:
                        async with session.get(
                            url, params=params, timeout=attempt_timeout
                        ) as response:
                            if response.status <= 299:
                                return await response.json(content_type=content_type)

                            status = response.status
                            body = await response.text()
                    except asyncio.TimeoutError as e:
                        if last_error is None:
                            raise
                        # A retry ran out of time. The error that caused the retry
                        # says more about the upstream problem than the timeout does.
                        status, body = last_error
                        self.log.warning(
                            "hathor_core_error",
                            path=path,
                            status=status,
                            body=body,
                            attempt=attempt + 1,
                            elapsed=round(monotonic() - start, 3),
                            retry_timed_out=True,
                            # Tells a connect timeout (ConnectionTimeoutError) from a
                            # slow response, e.g. a 200 whose body read timed out
                            error=repr(e),
                        )
                        return self._decode_error_body(status, body)

                    now = monotonic()
                    can_retry = (
                        status in self.RETRYABLE_STATUS_CODES and attempt < max_retries
                    )
                    fits_budget = (
                        deadline - now - self.RETRY_DELAY >= self.MIN_RETRY_ATTEMPT_TIME
                    )
                    if can_retry and fits_budget:
                        self.log.info(
                            "hathor_core_retry",
                            path=path,
                            status=status,
                            attempt=attempt + 1,
                            elapsed=round(now - start, 3),
                        )
                        last_error = (status, body)
                        await asyncio.sleep(self.RETRY_DELAY)
                        continue

                    self.log.warning(
                        "hathor_core_error",
                        path=path,
                        status=status,
                        body=body,
                        attempt=attempt + 1,
                        elapsed=round(now - start, 3),
                        # True when a retry was possible but did not fit the budget
                        budget_exhausted=can_retry and not fits_budget,
                    )
                    return self._decode_error_body(status, body)
        except Exception as e:
            self.log.error("hathor_core_error", path=path, error=repr(e))
            return {"error": repr(e)}

        return {"error": "max retries exceeded"}

    @staticmethod
    def _decode_error_body(status: int, body: str) -> Dict[Any, Any]:
        """Build the return value for an error response (status > 299).

        Whenever the body is valid JSON we return it as-is, so callers keep
        access to the server-provided error details. Some upstream errors
        (e.g. GCP load balancer 5xx) come back as plain text/HTML instead, so
        in that case we return the status together with the raw body, which
        usually carries enough context to understand what went wrong.

        :param status: HTTP status code of the response
        :param body: response body already read as text
        """
        try:
            decoded = json.loads(body)
        except ValueError:
            return {"error": f"status {status}", "body": body}

        if isinstance(decoded, dict):
            return decoded
        return {"error": f"status {status}", "body": decoded}

    async def post(
        self, path: str, body: Optional[dict] = None, timeout: Optional[float] = None
    ) -> Dict[Any, Any]:
        """Make a post request async

        :param path: path to be requested
        :type path: str
        :param body: body to be sent encoded as json
        :type body: Optional[dict]
        :param timeout: timeout in seconds
        :type timeout: Optional[float]
        """
        url = parse.urljoin(self.url, path)

        if not timeout:
            timeout = self.DEFAULT_TIMEOUT

        try:
            async with aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=timeout)
            ) as session:
                async with session.post(url, json=body) as response:
                    if response.status > 299:
                        self.log.warning(
                            "hathor_core_error",
                            path=path,
                            status=response.status,
                            body=await response.text(),
                        )
                    return await response.json()
        except Exception as e:
            self.log.error("hathor_core_error", path=path, error=repr(e))
            return {"error": repr(e)}


class HathorCoreClient:
    """Client to make requests

    :param url: url where the requests will be made, defaults to config `hathor_core_url`
    :type url: str, optional
    """

    # Used when the caller gives no timeout. `requests` has no timeout of its own, so
    # without this a fullnode that never answers would hold the caller forever.
    # It is below the default Lambda timeout of 6 seconds.
    DEFAULT_TIMEOUT = 5  # seconds

    def __init__(self, url: Optional[str] = None) -> None:
        self.url = url or HATHOR_CORE_URL
        self.log = logger.new(client="sync")

    def get_text(
        self, path: str, params: Optional[dict] = None, **kwargs: Any
    ) -> Optional[str]:
        """Make a get request

        :param path: path to be requested
        :type path: str
        :param params: params to be sent
        :type params: Optional[dict]
        :param **kwargs: kwargs for `requests.get`
        :type **kwargs: Any
        :return: request response
        :rtype: Optional[str]
        """
        url = parse.urljoin(self.url, path)
        kwargs.setdefault("timeout", self.DEFAULT_TIMEOUT)

        try:
            response = requests.get(url, params=params, **kwargs)
            if response.status_code != 200:
                self.log.warning(
                    "hathor_core_error",
                    path=path,
                    status=response.status_code,
                    body=response.text,
                )
                return None

            return response.text
        except requests.ReadTimeout:
            self.log.error("hathor_core_error", error="timeout", path=path)
            raise HathorCoreTimeout("timeout")
        except Exception as e:
            self.log.error("hathor_core_error", error=repr(e), path=path)
            return json.dumps({"error": repr(e)})

    def post_text(
        self, path: str, body: Optional[dict] = None, **kwargs: Any
    ) -> Optional[str]:
        """Make a post request with a json body
            Will return the text response without decoding.

        :param path: path to be requested
        :type path: str
        :param body: body to be sent encoded as json
        :type body: Optional[dict]
        :param **kwargs: kwargs for `requests.post`
        :type **kwargs: Any
        :return: request response
        :rtype: Optional[str]
        """
        url = parse.urljoin(self.url, path)
        kwargs.setdefault("timeout", self.DEFAULT_TIMEOUT)

        try:
            response = requests.post(url, json=body, **kwargs)
            if response.status_code != 200:
                self.log.warning(
                    "hathor_core_error",
                    path=path,
                    status=response.status_code,
                    body=response.text,
                )
                return None

            return response.text
        except requests.ReadTimeout:
            self.log.error("hathor_core_error", error="timeout", path=path)
            raise HathorCoreTimeout("timeout")
        except Exception as e:
            self.log.error("hathor_core_error", error=repr(e), path=path)
            return json.dumps({"error": repr(e)})

    def get(
        self, path: str, params: Optional[dict] = None, **kwargs: Any
    ) -> Optional[dict]:
        """Make a get request expecting a json encoded response

        :param path: path to be requested
        :type path: str
        :param params: params to be sent
        :type params: Optional[dict]
        :param **kwargs: kwargs for `requests.get`
        :type **kwargs: Any
        :return: request response
        :rtype: Optional[dict]
        """
        text = self.get_text(path, params=params, **kwargs)
        if not text:
            return None
        try:
            return json.loads(text)
        except json.JSONDecodeError as e:
            self.log.error("hathor_core_error", error=repr(e), path=path)
            return {"error": repr(e)}

    def post(
        self, path: str, body: Optional[dict] = None, **kwargs: Any
    ) -> Optional[dict]:
        """Make a post request expecting a json encoded response

        :param path: path to be requested
        :type path: str
        :param body: params to be sent
        :type body: Optional[dict]
        :param **kwargs: kwargs for `requests.post`
        :type **kwargs: Any
        :return: request response
        :rtype: Optional[dict]
        """
        text = self.post_text(path, body, **kwargs)
        if not text:
            return None
        try:
            return json.loads(text)
        except json.JSONDecodeError as e:
            self.log.error("hathor_core_error", error=repr(e), path=path)
            return {"error": repr(e)}
