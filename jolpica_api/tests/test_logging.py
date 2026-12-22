from __future__ import annotations

import logging
from collections.abc import Mapping

import pytest
from django.conf import settings
from django.test import RequestFactory
from opentelemetry.sdk.logs import LoggerProvider
from opentelemetry.sdk.logs.export import InMemoryLogRecordExporter, SimpleLogRecordProcessor
from opentelemetry.sdk.resources import DEPLOYMENT_ENVIRONMENT, SERVICE_VERSION

from jolpica_api.logging import CustomLoggingHandler, GunicornMetadataFilter, logger_provider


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


def _make_record(message: str) -> logging.LogRecord:
    return logging.LogRecord(
        name="gunicorn.access",
        level=logging.INFO,
        pathname=__file__,
        lineno=0,
        msg=message,
        args=None,
        exc_info=None,
    )


def _request_attrs(record: logging.LogRecord) -> dict[str, object]:
    return {key: value for key, value in vars(record).items() if key.startswith("request.")}


def test_metadata_filter_strips_block_with_empty_query_string() -> None:
    filter_ = GunicornMetadataFilter()
    record = _make_record(
        "82.1.59.6 - 1 'GET / HTTP/1.1' 200 16 - 'Mozilla/5.0' "
        "||HOST:prod.jolpi.ca||||PATH:/||||QUERY_STRING:||||METHOD:GET||"
        "||USER_AGENT:Mozilla/5.0||||IP:82.1.59.6||||USER:1||||DURATION:16||"
    )

    assert filter_.filter(record) is True
    assert "||" not in record.getMessage()
    assert record.getMessage() == "82.1.59.6 - 1 'GET / HTTP/1.1' 200 16 - 'Mozilla/5.0' "
    assert _request_attrs(record) == {
        "request.host": "prod.jolpi.ca",
        "request.path": "/",
        "request.query_string": "",
        "request.method": "GET",
        "request.user_agent": "Mozilla/5.0",
        "request.ip": "82.1.59.6",
        "request.user": "1",
        "request.duration": 16,
    }


def test_metadata_filter_strips_block_with_populated_query_string() -> None:
    filter_ = GunicornMetadataFilter()
    record = _make_record(
        "82.1.59.6 - 1 'GET /drivers HTTP/1.1' 200 16 - 'curl' "
        "||HOST:prod.jolpi.ca||||PATH:/drivers||||QUERY_STRING:limit=5&offset=10||"
    )

    assert filter_.filter(record) is True
    assert "||" not in record.getMessage()
    assert _request_attrs(record) == {
        "request.host": "prod.jolpi.ca",
        "request.path": "/drivers",
        "request.query_string": "limit=5&offset=10",
    }


def test_metadata_filter_only_extracts_trailing_block() -> None:
    filter_ = GunicornMetadataFilter()
    record = _make_record("a stray ||FAKE:value|| in the message ||HOST:prod.jolpi.ca||||PATH:/||")

    assert filter_.filter(record) is True
    assert record.getMessage() == "a stray ||FAKE:value|| in the message "
    assert _request_attrs(record) == {"request.host": "prod.jolpi.ca", "request.path": "/"}


def test_metadata_filter_leaves_plain_message_unchanged() -> None:
    filter_ = GunicornMetadataFilter()
    record = _make_record("a plain log message with no metadata block")

    assert filter_.filter(record) is True
    assert record.getMessage() == "a plain log message with no metadata block"
    assert _request_attrs(record) == {}


def test_emitted_attributes_emits_request_keys() -> None:
    filter_ = GunicornMetadataFilter()
    record = _make_record(
        "82.1.59.6 - 1 'GET / HTTP/1.1' 200 16 - 'Mozilla/5.0' ||HOST:prod.jolpi.ca||||PATH:/||||QUERY_STRING:||"
    )
    filter_.filter(record)

    attributes = _attributes(record)

    assert attributes["request.host"] == "prod.jolpi.ca"
    assert attributes["request.path"] == "/"
    assert attributes["request.query_string"] == ""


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


@pytest.mark.parametrize(("key", "attribute"), [("STATUS", "request.status"), ("DURATION", "request.duration")])
def test_metadata_filter_converts_numeric_value_to_int(key: str, attribute: str) -> None:
    filter_ = GunicornMetadataFilter()
    record = _make_record(f"'GET / HTTP/1.1' 200 ||{key}:200||||PATH:/||")

    assert filter_.filter(record) is True
    assert _request_attrs(record) == {attribute: 200, "request.path": "/"}
    assert isinstance(getattr(record, attribute), int)


@pytest.mark.parametrize(("key", "attribute"), [("STATUS", "request.status"), ("DURATION", "request.duration")])
def test_metadata_filter_keeps_non_numeric_value_as_string(key: str, attribute: str) -> None:
    filter_ = GunicornMetadataFilter()
    record = _make_record(f"'GET / HTTP/1.1' - ||{key}:-||||PATH:/||")

    assert filter_.filter(record) is True
    assert _request_attrs(record) == {attribute: "-", "request.path": "/"}


def test_logger_provider_resource_includes_application_version() -> None:
    assert logger_provider.resource.attributes[SERVICE_VERSION] == settings.VERSION


def test_logger_provider_resource_includes_deployment_environment() -> None:
    assert logger_provider.resource.attributes[DEPLOYMENT_ENVIRONMENT] == settings.DEPLOYMENT_ENV


def test_metadata_filter_extracts_cf_ray() -> None:
    record = _make_record("'GET / HTTP/1.1' 200 ||CF_RAY:8f1a2b3c4d5e6f70-LHR||")

    assert GunicornMetadataFilter().filter(record) is True
    assert _request_attrs(record) == {"request.cf_ray": "8f1a2b3c4d5e6f70-LHR"}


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


def test_metadata_filter_emits_user_attributes_with_otel_names() -> None:
    filter_ = GunicornMetadataFilter()
    record = _make_record("'GET / HTTP/1.1' 200 ||USER_ID:42||||AUTH_METHOD:token||")

    assert filter_.filter(record) is True
    assert vars(record)["user.id"] == "42"
    assert vars(record)["user.authentication.method"] == "token"
    assert _request_attrs(record) == {}


def test_metadata_filter_omits_user_attributes_when_absent() -> None:
    filter_ = GunicornMetadataFilter()
    record = _make_record("'GET / HTTP/1.1' 200 ||USER_ID:-||||AUTH_METHOD:-||||PATH:/||")

    assert filter_.filter(record) is True
    assert "user.id" not in vars(record)
    assert "user.authentication.method" not in vars(record)
    assert _request_attrs(record) == {"request.path": "/"}


def test_emitted_attributes_emits_user_attributes() -> None:
    filter_ = GunicornMetadataFilter()
    record = _make_record("'GET / HTTP/1.1' 200 ||USER_ID:42||||AUTH_METHOD:token||")
    filter_.filter(record)

    attributes = _attributes(record)

    assert attributes["user.id"] == "42"
    assert attributes["user.authentication.method"] == "token"


def test_metadata_filter_maps_accept_and_vary() -> None:
    record = _make_record("'GET / HTTP/1.1' 200 ||ACCEPT:application/json||||VARY:Accept, Origin||")

    assert GunicornMetadataFilter().filter(record) is True
    assert vars(record)["request.accept"] == "application/json"
    assert vars(record)["response.vary"] == "Accept, Origin"
