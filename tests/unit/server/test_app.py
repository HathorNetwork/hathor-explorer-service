import json
import sys
from io import BytesIO
from unittest.mock import patch

from prometheus_client import REGISTRY
from pytest import fixture

from server.app import App
from server.routes import load_routes

WITHOUT_ELASTIC = [
    "get_tokenbalances_handler",
    "get_tokenbalance_info_handler",
    "get_tokens_handler",
    "es_get_token_handler",
    "get_best_chain_height",
]
ORIGIN = "https://explorer.hathor.network"


@fixture(scope="module")
def app():
    return App(disabled=WITHOUT_ELASTIC)


def call(app, path, method="GET", query="", body=b"", **headers):
    environ = {
        "PATH_INFO": path,
        "REQUEST_METHOD": method,
        "QUERY_STRING": query,
        "CONTENT_LENGTH": str(len(body)) if body else "",
        "wsgi.input": BytesIO(body),
        **{f"HTTP_{name.upper()}": value for name, value in headers.items()},
    }
    captured = []
    chunks = app(environ, lambda *args: captured.append(args))
    [(status, response_headers)] = captured
    response = b"".join(chunks)
    headers = dict(response_headers)
    assert headers["Content-Length"] == str(len(response))
    return status, headers, response


class TestApp:
    def test_runs_the_handler(self, app):
        with patch("handlers.node_api.NodeApi") as node_api:
            node_api.return_value.get_transaction.return_value = {"success": True}
            status, headers, body = call(
                app, "/node_api/transaction", query="id=00", origin=ORIGIN
            )

        node_api.return_value.get_transaction.assert_called_once_with("00")
        assert status == "200 OK"
        assert json.loads(body) == {"success": True}
        assert headers["Access-Control-Allow-Origin"] == ORIGIN
        assert headers["Access-Control-Allow-Credentials"] == "true"
        assert headers["X-Accel-Expires"] == "10"

    def test_origin_not_allowed(self, app):
        _, headers, _ = call(app, "/node_api/transaction", origin="https://a.com")

        assert "Access-Control-Allow-Origin" not in headers

    def test_handler_error(self, app):
        status, headers, body = call(app, "/node_api/transaction", origin=ORIGIN)

        assert status == "400 Bad Request"
        assert json.loads(body) == {"error": "invalid_parameters"}
        assert headers["Content-Type"] == "application/json"
        assert headers["Access-Control-Allow-Origin"] == ORIGIN

    def test_post(self, app):
        with patch("handlers.node_api.NodeApi") as node_api:
            node_api.return_value.push_tx.return_value = {"success": False}
            status, _, _ = call(
                app, "/node_api/push_tx", "POST", body=b'{"hex_tx": "00"}'
            )

        node_api.return_value.push_tx.assert_called_once_with("00")
        assert status == "200 OK"

    def test_path_parameter(self, app):
        with patch("handlers.get_node_handler.GetNode") as get_node:
            get_node.return_value.get.return_value = None
            status, _, _ = call(app, "/node/abc")

        get_node.return_value.get.assert_called_once_with("abc")
        assert status == "404 Not Found"

    def test_preflight(self, app):
        status, headers, body = call(app, "/node_api/push_tx", "OPTIONS")

        assert status == "200 OK"
        assert headers["Access-Control-Allow-Methods"] == "OPTIONS,POST"
        assert body == b""

    def test_wrong_method(self, app):
        status, headers, _ = call(app, "/node_api/version", "POST")

        assert status == "405 Method Not Allowed"
        assert headers["Allow"] == "OPTIONS, GET"

    def test_unknown_and_disabled_paths(self, app):
        assert call(app, "/nope")[0] == "404 Not Found"
        status, headers, _ = call(app, "/tokens")
        assert status == "404 Not Found"
        assert headers["X-Accel-Expires"] == "10"

    def test_bug_in_a_handler(self, app):
        def boom(_event, _context):
            raise RuntimeError("secret detail")

        with patch.dict(app.handlers, node_api_get_version=boom):
            status, _, body = call(app, "/node_api/version")

        assert status == "500 Internal Server Error"
        assert b"secret" not in body

    def test_disabled_handler_is_not_imported(self):
        sys.modules.pop("handlers.token_api", None)
        App(disabled=WITHOUT_ELASTIC)

        assert "handlers.token_api" not in sys.modules

    def test_liveness(self, app):
        assert call(app, "/_live")[2] == b"ok"

    def test_metrics(self, app, tmp_path, monkeypatch):
        labels = {"function": "node_api_get_transaction", "status": "400"}
        name = "explorer_service_requests_total"
        before = REGISTRY.get_sample_value(name, labels) or 0
        call(app, "/node_api/transaction")
        assert REGISTRY.get_sample_value(name, labels) == before + 1

        monkeypatch.setenv("PROMETHEUS_MULTIPROC_DIR", str(tmp_path))
        status, headers, _ = call(app, "/metrics")
        assert status == "200 OK"
        assert headers["Content-Type"].startswith("text/plain")

    def test_every_handler_exists(self):
        with patch(
            "gateways.clients.elastic_search_client.ELASTIC_NODE", "http://es:9200"
        ):
            app = App()

        assert len(app.handlers) == len(load_routes())
