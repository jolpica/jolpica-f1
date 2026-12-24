from __future__ import annotations

import logging
import logging.config
from collections.abc import Mapping

from django.conf import settings
from django.test import RequestFactory
from opentelemetry.sdk.logs import LoggerProvider
from opentelemetry.sdk.logs.export import InMemoryLogRecordExporter, SimpleLogRecordProcessor
from opentelemetry.sdk.resources import DEPLOYMENT_ENVIRONMENT, SERVICE_VERSION

from jolpica_api.logging import LOG_CONFIG, CustomLoggingHandler, logger_provider


def _attributes(record: logging.LogRecord) -> Mapping[str, object]:
    """Emit the record through CustomLoggingHandler and return the exported OTel attributes."""
    exporter = InMemoryLogRecordExporter()
    provider = LoggerProvider()
    provider.add_log_record_processor(SimpleLogRecordProcessor(exporter))
    handler = CustomLoggingHandler(logger_provider=provider)
    if handler.filter(record):
        handler.emit(record)
    (log,) = exporter.get_finished_logs()
    return log.log_record.attributes or {}


def _make_django_request_record(**extra: object) -> logging.LogRecord:
    record = logging.LogRecord(
        name="django.request",
        level=logging.WARNING,
        pathname=__file__,
        lineno=0,
        msg="Not Found: %s",
        args=("/missing",),
        exc_info=None,
    )
    for key, value in extra.items():
        setattr(record, key, value)
    return record


def test_emitted_attributes_adds_int_request_status_for_django_request() -> None:
    request = RequestFactory().get("/missing")
    record = _make_django_request_record(status_code=404, request=request)

    attributes = _attributes(record)

    assert attributes["request.status"] == 404
    assert isinstance(attributes["request.status"], int)
    assert attributes["status_code"] == 404
    assert attributes["request.path"] == "/missing"
    assert "request" not in attributes


def test_emitted_attributes_adds_request_status_without_request() -> None:
    record = _make_django_request_record(status_code=500)

    attributes = _attributes(record)

    assert attributes["request.status"] == 500
    assert isinstance(attributes["request.status"], int)
    assert attributes["status_code"] == 500


def test_emitted_attributes_omits_request_status_without_status_code() -> None:
    record = _make_django_request_record()

    attributes = _attributes(record)

    assert "request.status" not in attributes
    assert "status_code" not in attributes


def test_logger_provider_resource_includes_application_version() -> None:
    assert logger_provider.resource.attributes[SERVICE_VERSION] == settings.VERSION


def test_logger_provider_resource_includes_deployment_environment() -> None:
    assert logger_provider.resource.attributes[DEPLOYMENT_ENVIRONMENT] == settings.DEPLOYMENT_ENV


def test_emitted_attributes_adds_cf_ray_for_django_request() -> None:
    request = RequestFactory().get("/missing", headers={"CF-Ray": "8f1a2b3c4d5e6f70-LHR"})
    record = _make_django_request_record(status_code=404, request=request)

    attributes = _attributes(record)

    assert attributes["request.cf_ray"] == "8f1a2b3c4d5e6f70-LHR"


def test_emitted_attributes_omits_cf_ray_when_absent() -> None:
    request = RequestFactory().get("/missing")
    record = _make_django_request_record(status_code=404, request=request)

    attributes = _attributes(record)

    assert "request.cf_ray" not in attributes


def test_emitted_attributes_adds_cf_worker_for_django_request() -> None:
    request = RequestFactory().get("/missing", headers={"CF-Worker": "example.com"})
    record = _make_django_request_record(status_code=429, request=request)

    attributes = _attributes(record)

    assert attributes["request.cf_worker"] == "example.com"


def test_emitted_attributes_omits_cf_worker_when_absent() -> None:
    request = RequestFactory().get("/missing")
    record = _make_django_request_record(status_code=429, request=request)

    attributes = _attributes(record)

    assert "request.cf_worker" not in attributes


def test_gunicorn_access_logger_is_disabled() -> None:
    """The proxy writes the access log; gunicorn must not emit its own, even with logconfig_dict set."""
    access_config = LOG_CONFIG["loggers"].get("gunicorn.access", {})
    previous_disabled = logging.getLogger("gunicorn.access").disabled
    logging.config.dictConfig(
        {"version": 1, "disable_existing_loggers": False, "loggers": {"gunicorn.access": access_config}}
    )
    try:
        assert not logging.getLogger("gunicorn.access").isEnabledFor(logging.INFO)
    finally:
        logging.getLogger("gunicorn.access").setLevel(logging.NOTSET)
        logging.getLogger("gunicorn.access").disabled = previous_disabled
