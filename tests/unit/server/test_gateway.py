import base64

from pytest import mark

from server.gateway import build_event, build_response, preflight
from server.routes import Route

ROUTE = Route(
    function="f",
    method="GET",
    path="/a",
    handler_path="handlers/a.b",
    cache_ttl=300,
    cache_params=(),
    private=False,
)


class TestBuildEvent:
    @mark.parametrize(
        "query_string,query,multi_query",
        [
            ("", None, None),
            ("id=1", {"id": "1"}, {"id": ["1"]}),
            ("id", {"id": ""}, {"id": [""]}),
            ("id=", {"id": ""}, {"id": [""]}),
            ("&id=1", {"id": "1"}, {"id": ["1"]}),
            # The last value wins
            ("id=1&id=2", {"id": "2"}, {"id": ["1", "2"]}),
            (
                "fields%5B%5D=a&fields[]=b",
                {"fields[]": "b"},
                {"fields[]": ["a", "b"]},
            ),
            ("q=a+b%2Bc%20d", {"q": "a b+c d"}, {"q": ["a b+c d"]}),
            ("q=%FF", {"q": "�"}, {"q": ["�"]}),
        ],
    )
    def test_query(self, query_string, query, multi_query):
        event = build_event(ROUTE, {}, query_string, {}, None)

        assert event["queryStringParameters"] == query
        assert event["multiValueQueryStringParameters"] == multi_query

    def test_everything_else(self):
        event = build_event(ROUTE, {"hash": "00"}, "", {"Origin": "o"}, "{}")

        assert event["pathParameters"] == {"hash": "00"}
        assert event["headers"] == {"Origin": "o"}
        assert event["body"] == "{}"


class TestBuildResponse:
    def test_headers(self):
        result = {
            "statusCode": 200,
            "body": "[]",
            "headers": {
                "content-type": "text/plain",
                "Access-Control-Allow-Credentials": True,
            },
        }
        response = build_response(ROUTE, result, "")

        assert response.status == 200
        assert response.body == b"[]"
        assert dict(response.headers) == {
            "content-type": "text/plain",
            "Access-Control-Allow-Credentials": "true",
            "X-Accel-Expires": "300",
        }

    def test_default_content_type(self):
        response = build_response(ROUTE, {"statusCode": 500, "body": "{}"}, "")

        assert response.headers == [("Content-Type", "application/json")]

    def test_empty_body(self):
        response = build_response(ROUTE, {"statusCode": 200, "body": None}, "")

        assert response.body == b""
        assert "X-Accel-Expires" not in dict(response.headers)

    @mark.parametrize(
        "accept,is_binary",
        [
            ("image/png", True),
            ("image/avif,image/webp,*/*;q=0.8", True),
            ("IMAGE/PNG", True),
            ("text/html,image/png", False),
            ("*/*", False),
            ("", False),
        ],
    )
    def test_binary(self, accept, is_binary):
        encoded = base64.b64encode(b"\x89PNG").decode()
        result = {"statusCode": 200, "body": encoded, "isBase64Encoded": True}

        response = build_response(ROUTE, result, accept)

        assert response.body == (b"\x89PNG" if is_binary else encoded.encode())

    @mark.parametrize(
        "status,body,ttl",
        [
            (200, '{"success": false}', "300"),
            (200, '{"error": "unknown_error"}', None),
            (200, "{}", None),
            (404, '{"error": "not_found"}', "10"),
            (400, '{"error": "invalid_parameters"}', "1"),
            (500, '{"error": "boom"}', None),
        ],
    )
    def test_cache(self, status, body, ttl):
        response = build_response(ROUTE, {"statusCode": status, "body": body}, "")

        assert dict(response.headers).get("X-Accel-Expires") == ttl


def test_preflight():
    response = preflight(ROUTE)

    assert response.status == 200
    assert response.body == b""
    headers = dict(response.headers)
    assert headers["Access-Control-Allow-Origin"] == "*"
    assert headers["Access-Control-Allow-Methods"] == "OPTIONS,GET"
