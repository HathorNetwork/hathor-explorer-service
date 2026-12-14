"""WSGI application that serves the Lambda handlers over HTTP.

Run it with `gunicorn -c server/gunicorn_conf.py server.wsgi`. The nginx config in
`deploy/nginx` goes in front, with the cache and the limits that API Gateway gives.
"""

from http import HTTPStatus
from time import monotonic
from typing import Any, Callable, Collection, Dict, Iterable, List, Optional

from common.logging import get_logger
from server import metrics
from server.gateway import (
    NOT_FOUND_CACHE_TTL,
    Response,
    build_event,
    build_response,
    preflight,
)
from server.routes import Handler, Route, Router, load_routes

logger = get_logger()

LIVENESS_PATH = "/_live"
METRICS_PATH = "/metrics"

Environ = Dict[str, Any]


class App:
    def __init__(
        self, routes: Optional[List[Route]] = None, disabled: Collection[str] = ()
    ) -> None:
        self.router = Router(load_routes() if routes is None else routes, disabled)
        # Import all the handlers now, so a config error stops the start and not a
        # request. A disabled function is not imported, and needs no config.
        self.handlers: Dict[str, Handler] = {
            route.function: route.load_handler() for route in self.router.routes
        }

    def __call__(
        self, environ: Environ, start_response: Callable[..., Any]
    ) -> Iterable[bytes]:
        response = self.respond(environ)
        status = HTTPStatus(response.status)
        headers = [*response.headers, ("Content-Length", str(len(response.body)))]
        start_response(f"{status.value} {status.phrase}", headers)
        return [response.body]

    def respond(self, environ: Environ) -> Response:
        path = environ["PATH_INFO"]
        method = environ["REQUEST_METHOD"]

        if path == LIVENESS_PATH:
            return Response(200, b"ok", [("Content-Type", "text/plain")])
        if path == METRICS_PATH:
            body, headers = metrics.render()
            return Response(200, body, list(headers))

        # WSGI gives the bytes of the path as latin-1
        route, path_params = self.router.match(
            path.encode("latin-1").decode("utf-8", "replace")
        )
        if route is None:
            response = Response.message(404, "Not Found")
            # nginx knows the routes, so this is a disabled function
            response.headers.append(("X-Accel-Expires", str(NOT_FOUND_CACHE_TTL)))
            return response
        if method == "OPTIONS":
            return preflight(route)
        if method != route.method:
            response = Response.message(405, "Method Not Allowed")
            response.headers.append(("Allow", f"OPTIONS, {route.method}"))
            return response

        return self._run(route, path_params, environ)

    def _run(
        self, route: Route, path_params: Dict[str, str], environ: Environ
    ) -> Response:
        start = monotonic()
        with metrics.IN_PROGRESS.track_inprogress():
            try:
                event = build_event(
                    route,
                    path_params,
                    environ.get("QUERY_STRING", ""),
                    _headers(environ),
                    _body(environ),
                )
                # No handler uses the Lambda context
                result = self.handlers[route.function](event, None)
                response = build_response(route, result, environ.get("HTTP_ACCEPT", ""))
            except Exception as error:
                # The handlers turn their own errors into a response, so this is a bug
                logger.exception(error, function=route.function)
                response = Response.message(500, "Internal server error")
        metrics.DURATION.labels(route.function).observe(monotonic() - start)
        metrics.REQUESTS.labels(route.function, str(response.status)).inc()
        return response


def _headers(environ: Environ) -> Dict[str, str]:
    """Return the request headers, e.g. `HTTP_USER_AGENT` as `User-Agent`"""
    return {
        key[len("HTTP_") :].replace("_", "-").title(): value
        for key, value in environ.items()
        if key.startswith("HTTP_")
    }


def _body(environ: Environ) -> Optional[str]:
    length = int(environ.get("CONTENT_LENGTH") or 0)
    if not length:
        return None
    return environ["wsgi.input"].read(length).decode("utf-8", "replace")
