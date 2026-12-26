"""Gunicorn Configuration

https://gunicorn.org/reference/settings/
"""

from typing import Any

from gunicorn.http.message import Request
from gunicorn.workers.base import Worker

from jolpica_api.logging import LOG_CONFIG, shutdown_logging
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

# Requests are logged by the reverse proxy (Caddy); gunicorn.access is silenced in LOG_CONFIG.
logconfig_dict = LOG_CONFIG


def pre_request(worker: Worker, req: Request) -> None:
    """Gunicorn server hook: https://gunicorn.org/reference/settings/#pre_request

    A hook rather than middleware, so the span also covers response handling after the app returns.
    """
    start_request_span(req.headers)


def post_request(worker: Worker, req: Request, environ: dict[str, Any], resp: Any) -> None:
    """Gunicorn server hook: https://gunicorn.org/reference/settings/#post_request"""
    end_request_span()


def worker_exit(server: Any, worker: Worker) -> None:
    """Gunicorn server hook: https://gunicorn.org/reference/settings/#worker_exit"""
    shutdown_metrics()
    shutdown_logging()
