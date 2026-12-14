"""Translation between HTTP and the events and responses of the API Gateway proxy."""

import base64
import json
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import parse_qsl

from server.routes import Route

# The `provider.apiGateway.binaryMediaTypes` of serverless.yml
BINARY_MEDIA_PREFIX = "image/"

# The longest time to cache a "not found". The item may be created at any moment.
NOT_FOUND_CACHE_TTL = 10

# A request without a required parameter always gets the same answer. This short time is
# enough for equal requests that arrive together, which nginx sends one at a time.
BAD_REQUEST_CACHE_TTL = 1

# What the CORS mock of API Gateway returns for an `OPTIONS` request
PREFLIGHT_HEADERS = [
    ("Content-Type", "application/json"),
    ("Access-Control-Allow-Origin", "*"),
    (
        "Access-Control-Allow-Headers",
        "Content-Type,X-Amz-Date,Authorization,X-Api-Key,X-Amz-Security-Token,"
        "X-Amz-User-Agent,X-Amzn-Trace-Id",
    ),
]


@dataclass
class Response:
    status: int
    body: bytes = b""
    headers: List[Tuple[str, str]] = field(default_factory=list)

    @classmethod
    def message(cls, status: int, message: str) -> "Response":
        """A response that no handler produced"""
        body = json.dumps({"message": message}).encode()
        return cls(status, body, [("Content-Type", "application/json")])


def preflight(route: Route) -> Response:
    methods = ("Access-Control-Allow-Methods", f"OPTIONS,{route.method}")
    return Response(200, headers=[*PREFLIGHT_HEADERS, methods])


def build_event(
    route: Route,
    path_params: Dict[str, str],
    query_string: str,
    headers: Dict[str, str],
    body: Optional[str],
) -> Dict[str, Any]:
    """Build the part of the API Gateway proxy event that the handlers read"""
    query: Dict[str, str] = {}
    multi_query: Dict[str, List[str]] = {}
    for key, value in parse_qsl(query_string, keep_blank_values=True):
        # API Gateway gives the last value of a repeated parameter
        query[key] = value
        multi_query.setdefault(key, []).append(value)

    return {
        "httpMethod": route.method,
        "path": route.path,
        "pathParameters": path_params or None,
        "queryStringParameters": query or None,
        "multiValueQueryStringParameters": multi_query or None,
        "headers": headers,
        "body": body,
    }


def build_response(route: Route, result: Dict[str, Any], accept: str) -> Response:
    """Convert what a handler returned into an HTTP response"""
    body = (result.get("body") or "").encode()
    if result.get("isBase64Encoded") and _accepts_binary(accept):
        body = base64.b64decode(body)

    headers = {
        name: _header_value(value)
        for name, value in (result.get("headers") or {}).items()
    }
    if "content-type" not in {name.lower() for name in headers}:
        headers["Content-Type"] = "application/json"

    status = int(result["statusCode"])
    ttl = _cache_ttl(route, status, body)
    if ttl:
        # For the nginx in front, which does not pass it on to the client
        headers["X-Accel-Expires"] = str(ttl)

    return Response(status, body, list(headers.items()))


def _accepts_binary(accept: str) -> bool:
    """API Gateway decodes the body only when the first accepted type is binary"""
    return accept.split(",")[0].strip().lower().startswith(BINARY_MEDIA_PREFIX)


def _header_value(value: Any) -> str:
    return str(value).lower() if isinstance(value, bool) else str(value)


def _cache_ttl(route: Route, status: int, body: bytes) -> int:
    if status == 404:
        return min(route.cache_ttl, NOT_FOUND_CACHE_TTL)
    if status == 400:
        return min(route.cache_ttl, BAD_REQUEST_CACHE_TTL)
    # The node API handlers answer 200 when the fullnode fails, with one of these bodies
    failed = body in (b"", b"{}") or body.startswith(b'{"error"')
    return route.cache_ttl if status == 200 and not failed else 0
