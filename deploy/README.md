# Container runtime for the API

The API can run as AWS Lambda functions, or as containers in any host. Both serve the
routes of `serverless.yml` with the code in `handlers/`.

```
client ─▶ TLS proxy ─▶ nginx ─▶ api (gunicorn) ─▶ fullnode, Redis, S3
                       cache    server/
                       limits
```

- **`server/`** is a WSGI application. It turns each request into the event that API
  Gateway sends to a Lambda, calls the handler, and turns the result into the response.
- **`nginx/`** has the cache and the limits that API Gateway gives. It uses the TTL and the
  cache key parameters of `serverless.yml`.
- **`compose.yml`** runs everything: `make run-api`, then
  `curl http://127.0.0.1:8953/node_api/version`.

`/node` and `/network` are empty until a data collector (`Dockerfile_Daemons`) writes to the
same Redis, with the same `REDIS_KEY_PREFIX`.

## Changing a route

Change `serverless.yml`, run `make nginx-routes`, and commit the result. A test fails if the
generated files are out of date.

A cached route receives only the query parameters in its `cacheKeyParameters`. So a
parameter that the handler reads must be there, and a test checks it.

## Configuration of the API

| Variable | Meaning |
|---|---|
| `HATHOR_CORE_URL` | The fullnode |
| `CORS_ALLOWED_REGEX` | The allowed origins. nginx needs the same value |
| `REDIS_HOST`, `REDIS_PORT`, `REDIS_DB`, `REDIS_KEY_PREFIX` | Redis, shared with the data collector |
| `METADATA_BUCKET`, `AWS_DEFAULT_REGION` | The S3 bucket with the metadata |
| `S3_UNSIGNED` | `true` to read a public bucket without credentials |
| `HEALTHCHECK_*_ENABLED` | What `/health` checks |
| `API_DISABLED_FUNCTIONS` | Functions of `serverless.yml` that are not served, separated by commas. They answer 404, and need no configuration |
| `GUNICORN_WORKERS`, `GUNICORN_THREADS` | 2 and 32 by default. The limits in the nginx config assume 64 threads in total |
| `PORT` | 8954 by default |

## Endpoints for the internal network

nginx does not expose these. They are in the port of the API:

- `/_live`: the process answers. It checks no dependency.
- `/health`: the state of the dependencies, as in the Lambda deployment.
- `/metrics`: Prometheus metrics, `explorer_service_*`. A request that hits the cache does
  not reach the API and is not counted. The access log of nginx has all the requests, with
  the result of the cache.

## The TLS proxy

- It must be in a private network (`set_real_ip_from` in the nginx config).
- It must replace the `X-Forwarded-For` header that the client sent. The limit by IP uses it.

## Differences from API Gateway

| | API Gateway | Container |
|---|---|---|
| Unknown path | 403 | 404 |
| Wrong method | 403 | 405 |
| `HEAD` | 403 | Same as `GET` in the cached routes |
| `token/{hash}` without the `Origin` header | 400 | Works |
| `/health` | Needs an API key | Internal network only |
| Error from the fullnode | Cached as any response | Not cached. `token/{hash}` answers "not found", as below |
| "Not found" | Cached for the TTL of the route | Cached for 10 seconds at most |
| The API gives a 5xx, or a timeout | The error | The last good response, if nginx still has it |

Most of the `node_api` handlers answer 200 with `{"error": "unknown_error"}` when the
fullnode fails, and that answer goes to the client in both. The header `X-Cache-Status` shows
where a response came from: `STALE` is an expired one, used because the API failed.

## Deploying a new version

- The nginx files must be of the same version as the API image. nginx reads them only when
  it starts, and `docker compose up -d` does not notice a change in them. So run
  `docker compose up -d --force-recreate nginx` too.
- The cache survives a restart. If `HATHOR_CORE_URL` or `METADATA_BUCKET` changes to another
  network, remove the `nginx-cache` volume.
