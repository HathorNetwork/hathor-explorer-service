from server.nginx import OUTPUT_DIR, render, render_locations
from server.routes import Route


def _route(**kwargs):
    defaults = dict(
        function="f",
        method="GET",
        path="/a",
        handler_path="handlers/a.b",
        cache_ttl=0,
        cache_params=(),
        private=False,
    )
    return Route(**{**defaults, **kwargs})


class TestNginx:
    def test_generated_files_are_up_to_date(self):
        """If this fails, run `make nginx-routes` and commit the result."""
        files = {path.name: path.read_text() for path in OUTPUT_DIR.iterdir()}

        assert files == render()

    def test_uncached_route_keeps_the_query(self):
        config = render_locations([_route()])

        assert "location = /a {" in config
        assert "proxy_cache" not in config
        assert "set $args" not in config

    def test_cached_route_sends_only_the_key_parameters(self):
        config = render_locations(
            [_route(path="/a/{id}", cache_ttl=10, cache_params=("x", "y"))]
        )

        assert "location ~ ^/a/(?<path_id>[A-Za-z0-9_.-]+)$ {" in config
        assert 'set $args "$query_x$query_y";' in config
        assert "proxy_cache fast;" in config
        assert "proxy_pass http://limits/a/$path_id$is_args$args;" in config

    def test_long_ttl_uses_the_slow_zone(self):
        assert "proxy_cache slow;" in render_locations([_route(cache_ttl=300)])

    def test_private_route_is_not_public(self):
        assert "location" not in render_locations([_route(private=True)])
        assert "/health" not in render()["locations.conf"]
