import ast
from pathlib import Path

from pytest import fixture, mark, raises

from server.routes import Router, load_routes

ROOT = Path(__file__).resolve().parents[3]


@fixture(scope="module")
def routes():
    return load_routes()


def _by_function(routes):
    return {route.function: route for route in routes}


class TestLoadRoutes:
    def test_reads_every_http_function(self, routes):
        assert len(routes) == 37
        assert len({(route.method, route.path) for route in routes}) == 37
        # These are invoked directly, and not by HTTP
        functions = _by_function(routes)
        assert "node_data_aggregator_handler" not in functions
        assert "create_or_update_dag_metadata" not in functions

    def test_reads_the_cache_config(self, routes):
        route = _by_function(routes)["node_api_get_address_search"]

        assert route.method == "GET"
        assert route.path == "/node_api/address_search"
        assert route.handler_path == "handlers/node_api.get_address_search"
        assert route.cache_ttl == 300
        assert route.cache_params == ("address", "count", "token", "page", "hash")
        assert route.private is False

    def test_routes_without_cache(self, routes):
        uncached = {route.function for route in routes if not route.cache_ttl}

        assert uncached == {
            "get_node_handler",
            "list_nodes_handler",
            "get_network_handler",
            "node_api_push_tx",
            "node_api_nc_state",
            "healthcheck_handler",
        }

    def test_only_the_healthcheck_is_private(self, routes):
        assert [r.function for r in routes if r.private] == ["healthcheck_handler"]

    @mark.parametrize("route", load_routes(), ids=lambda route: route.function)
    def test_cache_key_has_all_the_parameters_of_the_handler(self, route):
        """The nginx in front sends only the parameters of the key to a cached route"""
        module, name = route.handler_path.rsplit(".", 1)
        tree = ast.parse((ROOT / f"{module}.py").read_text())
        [function] = [
            node
            for node in tree.body
            if isinstance(node, ast.FunctionDef) and node.name == name
        ]
        used = set()
        for node in ast.walk(function):
            if isinstance(node, ast.Call) and node.args:
                target, key = ast.unparse(node.func), node.args[0]
                if target == "event.query.get":
                    assert isinstance(key, ast.Constant)
                    used.add(key.value)
            elif isinstance(node, ast.Subscript):
                if ast.unparse(node.value) == "event.query":
                    assert isinstance(node.slice, ast.Constant)
                    used.add(node.slice.value)

        if route.cache_ttl:
            assert used <= set(route.cache_params)


class TestRouter:
    @mark.parametrize(
        "path,function,params",
        [
            ("/node", "list_nodes_handler", {}),
            ("/node/", "list_nodes_handler", {}),
            ("/node//", "list_nodes_handler", {}),
            ("/node/abc", "get_node_handler", {"hash": "abc"}),
            ("/tokens", "get_tokens_handler", {}),
            ("/tokens/00", "es_get_token_handler", {"token_id": "00"}),
            (
                "/node_api/graphviz/neighbours.dot",
                "node_api_gviz_dot_neighbors",
                {},
            ),
        ],
    )
    def test_match(self, routes, path, function, params):
        route, path_params = Router(routes).match(path)

        assert route.function == function
        assert path_params == params

    @mark.parametrize(
        "path",
        ["", "/", "/nope", "/node/a/b", "/token", "/node_api/graphviz/neighboursXdot"],
    )
    def test_no_match(self, routes, path):
        assert Router(routes).match(path) == (None, {})

    def test_disabled(self, routes):
        router = Router(routes, disabled=["get_tokens_handler"])

        assert router.match("/tokens") == (None, {})
        assert router.match("/tokens/00")[0] is not None

    def test_disabled_must_exist(self, routes):
        with raises(ValueError, match="typo"):
            Router(routes, disabled=["typo"])
