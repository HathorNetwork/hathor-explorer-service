"""The HTTP routes of the API, read from `serverless.yml`.

The Lambda deployment and the container serve the same routes, from one definition.
"""

import re
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path
from typing import Any, Callable, Collection, Dict, List, Optional, Tuple

import yaml

SERVERLESS_FILE = Path(__file__).resolve().parent.parent / "serverless.yml"

Handler = Callable[[dict, Any], dict]


@dataclass(frozen=True)
class Route:
    function: str
    """Name of the function in `serverless.yml`"""
    method: str
    path: str
    """Path with a leading and no trailing slash, e.g. `/token/{hash}`"""
    handler_path: str
    """Where the handler is, e.g. `handlers/node_api.get_version`"""
    cache_ttl: int
    """Seconds the response can be cached, or 0"""
    cache_params: Tuple[str, ...]
    """Query parameters that are part of the cache key"""
    private: bool

    @property
    def path_params(self) -> List[str]:
        return re.findall(r"{(\w+)}", self.path)

    @property
    def pattern(self) -> "re.Pattern[str]":
        # Split keeps the names of the parameters at the odd positions
        parts = re.split(r"{(\w+)}", self.path)
        return re.compile(
            "".join(
                f"(?P<{part}>[^/]+)" if i % 2 else re.escape(part)
                for i, part in enumerate(parts)
            )
        )

    def load_handler(self) -> Handler:
        module, function = self.handler_path.rsplit(".", 1)
        return getattr(import_module(module.replace("/", ".")), function)


def load_routes(path: Path = SERVERLESS_FILE) -> List[Route]:
    """Read every HTTP route of `serverless.yml`"""
    functions = yaml.safe_load(path.read_text())["functions"]
    return [
        _build_route(name, function["handler"], event["http"])
        for name, function in functions.items()
        for event in function.get("events", [])
        if "http" in event
    ]


def _build_route(name: str, handler: str, http: Dict[str, Any]) -> Route:
    caching = http.get("caching", {})
    enabled = caching.get("enabled", False)
    names = [param["name"] for param in caching.get("cacheKeyParameters", [])]
    prefix = "request.querystring."
    return Route(
        function=name,
        method=http["method"].upper(),
        path="/" + http["path"].strip("/"),
        handler_path=handler,
        cache_ttl=caching["ttlInSeconds"] if enabled else 0,
        cache_params=tuple(n[len(prefix) :] for n in names if n.startswith(prefix)),
        private=http.get("private", False),
    )


class Router:
    """Finds the route of a request"""

    def __init__(self, routes: List[Route], disabled: Collection[str] = ()) -> None:
        unknown = set(disabled) - {route.function for route in routes}
        if unknown:
            raise ValueError(f"Unknown functions to disable: {sorted(unknown)}")

        self.routes = [route for route in routes if route.function not in disabled]
        self._static = {r.path: r for r in self.routes if not r.path_params}
        self._dynamic = [(r.pattern, r) for r in self.routes if r.path_params]

    def match(self, path: str) -> Tuple[Optional[Route], Dict[str, str]]:
        """Return the route of the path, and the values of its path parameters.

        API Gateway ignores the slashes at the end of the path, and so does this.
        """
        path = path.rstrip("/")
        if path in self._static:
            return self._static[path], {}
        for pattern, route in self._dynamic:
            match = pattern.fullmatch(path)
            if match:
                return route, match.groupdict()
        return None, {}
