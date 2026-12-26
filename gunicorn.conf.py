"""Gunicorn Configuration

https://gunicorn.org/reference/settings/
"""

from typing import Any

from gunicorn.http.message import Request
from gunicorn.workers.base import Worker

from jolpica_api.logging import LOG_CONFIG
from jolpica_api.metrics import shutdown_metrics
from jolpica_api.tracing import end_request_span, start_request_span

wsgi_app = "jolpica_api.wsgi:application"

bind = "0.0.0.0:5000"

workers = 4

threads = 5

worker_class = "gthread"

# Should be longer than the reverse proxy's idle timeout.
keepalive = 75

# Recycle workers periodically to bound per-process memory growth
# (gthread's timeout does not cover request threads, so this is our only recycle).
max_requests = 20000
max_requests_jitter = 2000

access_log_format = (
    "%({x-forwarded-for}i)s %(u)s %(M)s '%(r)s' %(s)s %(b)s %({origin}i)s '%(a)s'"
    " ||HOST:%({Host}i)s||"
    "||PATH:%(U)s||"
    "||QUERY_STRING:%(q)s||"
    "||METHOD:%(m)s||"
    "||USER_AGENT:%(a)s||"
    "||IP:%({x-forwarded-for}i)s||"
    "||DURATION:%(M)s||"
    "||STATUS:%(s)s||"
    "||REFERER:%({referer}i)s||"
    "||ORIGIN:%({origin}i)s||"
    "||ACCEPT:%({accept}i)s||"
    "||VARY:%({vary}o)s||"
    "||CF_WORKER:%({cf-worker}i)s||"
    "||CF_RAY:%({cf-ray}i)s||"
    "||USER_ID:%({x-jolpica-user-id}o)s||"
    "||AUTH_METHOD:%({x-jolpica-user-auth-method}o)s||"
)

logconfig_dict = LOG_CONFIG


def pre_request(worker: Worker, req: Request) -> None:
    """Gunicorn server hook: https://gunicorn.org/reference/settings/#pre_request

    A hook rather than middleware, so the span also covers the access log written after the app returns.
    """
    start_request_span(req.headers)


def post_request(worker: Worker, req: Request, environ: dict[str, Any], resp: Any) -> None:
    """Gunicorn server hook: https://gunicorn.org/reference/settings/#post_request"""
    end_request_span()


def worker_exit(server: Any, worker: Worker) -> None:
    """Gunicorn server hook: https://gunicorn.org/reference/settings/#worker_exit

    Runs in the worker process, so it can flush that worker's unexported metrics.
    """
    shutdown_metrics()
