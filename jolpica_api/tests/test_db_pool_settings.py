import importlib.util
from pathlib import Path

from django.conf import settings

GUNICORN_CONF = Path(__file__).resolve().parents[2] / "gunicorn.conf.py"


def _gunicorn_threads() -> int:
    spec = importlib.util.spec_from_file_location("gunicorn_conf", GUNICORN_CONF)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return int(module.threads)


def test_db_pool_max_size_matches_gunicorn_threads() -> None:
    """The pool's default max_size must follow gunicorn's `threads`, so request threads never wait for a connection.

    If you deliberately want fewer connections than threads (threads sharing connections), change this test with it.
    """
    pool = settings.DATABASES["default"]["OPTIONS"]["pool"]
    assert pool["max_size"] == _gunicorn_threads()
    assert settings.DATABASES["default"]["CONN_MAX_AGE"] == 0
