"""The call that the fullnode gets, and the response, for a request to each route."""

import json
from unittest.mock import patch

from pytest import fixture, mark

from tests.unit.server.test_app import app, call  # noqa: F401

CLIENT = "gateways.clients.hathor_core_client"

# path, query string -> fullnode path, fullnode parameters
NODE_API = [
    ("version", "", "version", None),
    ("feature", "block=b", "feature", {"block": "b"}),
    ("dashboard_tx", "block=1&tx=2", "dashboard_tx", {"block": "1", "tx": "2"}),
    ("transaction_acc_weight", "id=a", "transaction_acc_weight", {"id": "a"}),
    (
        "token_history",
        "id=a&count=5&hash=h&page=next&timestamp=9",
        "thin_wallet/token_history",
        {"id": "a", "count": "5", "hash": "h", "page": "next", "timestamp": "9"},
    ),
    ("transaction", "id=a", "transaction", {"id": "a"}),
    (
        "transactions",
        "type=tx&count=5&hash=h&page=next&timestamp=9",
        "transaction",
        {"type": "tx", "count": "5", "hash": "h", "page": "next", "timestamp": "9"},
    ),
    ("token", "id=a", "thin_wallet/token", {"id": "a"}),
    ("decode_tx", "hex_tx=00", "decode_tx", {"hex_tx": "00"}),
    (
        "graphviz/neighbours.dot",
        "tx=a&graph_type=funds&max_level=1",
        "graphviz/neighbours.dot/",
        {"tx": "a", "graph_type": "funds", "max_level": "1"},
    ),
    (
        "nc_state",
        "id=a&fields[]=x&fields[]=y&balances%5B%5D=b&calls[]=c()",
        "nano_contract/state",
        {"id": "a", "fields[]": ["x", "y"], "balances[]": ["b"], "calls[]": ["c()"]},
    ),
    (
        "nc_history",
        "id=a&after=h&count=5",
        "nano_contract/history",
        {"id": "a", "after": "h", "count": "5"},
    ),
    (
        "nc_blueprint_information",
        "blueprint_id=a",
        "nano_contract/blueprint/info",
        {"blueprint_id": "a"},
    ),
    (
        "nc_blueprint_source_code",
        "blueprint_id=a",
        "nano_contract/blueprint/source",
        {"blueprint_id": "a"},
    ),
    (
        "nc_builtin_blueprints",
        "after=a&count=5&search=s",
        "nano_contract/blueprint/builtin",
        {"after": "a", "count": "5", "search": "s"},
    ),
    (
        "nc_on_chain_blueprints",
        "before=a&count=5&search=s&order=asc",
        "nano_contract/blueprint/on_chain",
        {"before": "a", "count": "5", "search": "s", "order": "asc"},
    ),
    (
        "nc_creation_list",
        "after=a&count=5&search=s&order=asc",
        "nano_contract/creation/",
        {"after": "a", "count": "5", "search": "s", "order": "asc"},
    ),
    ("nc_execution_logs", "id=a", "nano_contract/logs", {"id": "a"}),
    ("address_balance", "address=H", "thin_wallet/address_balance", {"address": "H"}),
    (
        "address_search",
        "address=H&count=5&page=next&hash=h&token=00",
        "thin_wallet/address_search",
        {"address": "H", "count": "5", "page": "next", "hash": "h", "token": "00"},
    ),
]
WITH_REQUIRED_PARAMETERS = [
    path
    for path, *_ in NODE_API
    if path
    not in (
        "version",
        "feature",
        "nc_builtin_blueprints",
        "nc_on_chain_blueprints",
        "nc_creation_list",
    )
]


@fixture
def fullnode():
    with patch(f"{CLIENT}.requests") as requests, patch(
        f"{CLIENT}.HATHOR_CORE_URL", "https://node"
    ), patch("gateways.node_api_gateway.CacheClient") as cache:
        cache.return_value.get.return_value = None
        for method in (requests.get, requests.post):
            method.return_value.status_code = 200
            method.return_value.text = '{"success": true}'
        yield requests


@mark.parametrize("path,query,node_path,params", NODE_API, ids=lambda v: str(v)[:30])
def test_node_api(app, fullnode, path, query, node_path, params):  # noqa: F811
    status, _, body = call(app, f"/node_api/{path}", query=query)

    assert status == "200 OK"
    assert json.loads(body) == {"success": True}
    [request] = fullnode.get.call_args_list
    assert request.args == (f"https://node/v1a/{node_path}",)
    sent = request.kwargs["params"]
    # `requests` does not send the parameters with None
    assert (sent and {k: v for k, v in sent.items() if v is not None}) == params
    assert request.kwargs["timeout"] in (5, 10)


@mark.parametrize("path", WITH_REQUIRED_PARAMETERS)
def test_node_api_required_parameters(app, fullnode, path):  # noqa: F811
    status, _, body = call(app, f"/node_api/{path}")

    assert status == "400 Bad Request"
    assert json.loads(body) == {"error": "invalid_parameters"}
    fullnode.get.assert_not_called()


@mark.parametrize("path", ["address_search", "token_history", "transactions"])
def test_node_api_pagination_needs_the_page(app, fullnode, path):  # noqa: F811
    query = "address=H&id=a&type=tx&count=5&hash=h"
    status, _, _ = call(app, f"/node_api/{path}", query=query)

    assert status == "400 Bad Request"


@mark.parametrize("path,query,_node_path,_params", NODE_API, ids=lambda v: str(v)[:30])
def test_node_api_fullnode_error_is_not_cached(
    app, fullnode, path, query, _node_path, _params  # noqa: F811
):
    fullnode.get.return_value.status_code = 502
    _, headers, _ = call(app, f"/node_api/{path}", query=query)

    assert "X-Accel-Expires" not in headers


def test_push_tx(app, fullnode):  # noqa: F811
    body = b'{"hex_tx": "00"}'
    status, headers, _ = call(app, "/node_api/push_tx", "POST", body=body)

    assert status == "200 OK"
    assert "X-Accel-Expires" not in headers
    [request] = fullnode.post.call_args_list
    assert request.args == ("https://node/v1a/push_tx",)
    assert request.kwargs["json"] == {"hex_tx": "00"}


def test_push_tx_without_body(app, fullnode):  # noqa: F811
    assert call(app, "/node_api/push_tx", "POST")[0] == "400 Bad Request"


@mark.parametrize(
    "path,usecase,method,found",
    [
        ("/node/a", "handlers.get_node_handler.GetNode", "get", {"id": "a"}),
        ("/token/a", "handlers.get_token_handler.GetToken", "get", {"id": "a"}),
        ("/network", "handlers.get_network_handler.GetNetwork", "get", {"nodes": []}),
        ("/metadata/dag", "handlers.dag_metadata_handler.Metadata", "get", "{}"),
        ("/metadata/icon", "handlers.icon_metadata_handler.Metadata", "get", b"PNG"),
    ],
)
def test_found_and_not_found(app, path, usecase, method, found):  # noqa: F811
    with patch(usecase) as mocked:
        getattr(mocked.return_value, method).return_value = found
        assert call(app, path, query="id=a", accept="image/png")[0] == "200 OK"
        getattr(mocked.return_value, method).return_value = None
        assert call(app, path, query="id=a")[0] == "404 Not Found"


@mark.parametrize("path", ["/metadata/dag", "/metadata/icon"])
def test_metadata_needs_the_id(app, path):  # noqa: F811
    with patch("usecases.metadata.MetadataGateway"):
        assert call(app, path)[0] == "400 Bad Request"


def test_list_nodes(app):  # noqa: F811
    with patch("handlers.list_nodes_handler.ListAvailableNodes") as mocked:
        mocked.return_value.list.return_value = ["a"]
        status, _, body = call(app, "/node/")

    assert status == "200 OK"
    assert json.loads(body) == ["a"]


def test_health(app):  # noqa: F811
    with patch("handlers.get_healthcheck.GetHealthcheck") as mocked:
        mocked.return_value.get_service_health.return_value = {"status": "fail"}, 503
        status, _, body = call(app, "/health")

    assert status == "503 Service Unavailable"
    assert json.loads(body) == {"status": "fail"}
