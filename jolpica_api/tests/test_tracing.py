from __future__ import annotations

import logging
from collections.abc import Iterator

import pytest
from opentelemetry import trace
from opentelemetry.sdk.logs import LoggerProvider
from opentelemetry.sdk.logs.export import InMemoryLogRecordExporter, SimpleLogRecordProcessor

from jolpica_api.logging import LOG_CONFIG, CustomLoggingHandler
from jolpica_api.tracing import end_request_span, start_request_span

TRACE_ID = "4bf92f3577b34da6a3ce929d0e0e4736"
PARENT_SPAN_ID = "00f067aa0ba902b7"
TRACEPARENT = f"00-{TRACE_ID}-{PARENT_SPAN_ID}-01"


@pytest.fixture
def request_span() -> Iterator[None]:
    start_request_span([("TRACEPARENT", TRACEPARENT), ("HOST", "api.jolpi.ca")])
    try:
        yield
    finally:
        end_request_span()


def _current_ids() -> tuple[str, str]:
    span_context = trace.get_current_span().get_span_context()
    return trace.format_trace_id(span_context.trace_id), trace.format_span_id(span_context.span_id)


def _record(message: str) -> logging.LogRecord:
    """Create a record through the installed record factory, as loggers do."""
    return logging.getLogRecordFactory()("test", logging.INFO, __file__, 0, message, None, None)


def _standard_formatter() -> logging.Formatter:
    config = LOG_CONFIG["formatters"]["standard"]
    return logging.Formatter(config["format"], defaults=config["defaults"])


def test_request_span_continues_proxy_trace_with_new_span(request_span: None) -> None:
    trace_id, span_id = _current_ids()

    assert trace_id == TRACE_ID
    assert span_id != PARENT_SPAN_ID


def test_end_request_span_restores_previous_context() -> None:
    start_request_span([("TRACEPARENT", TRACEPARENT)])
    end_request_span()

    assert not trace.get_current_span().get_span_context().is_valid


def test_end_request_span_without_start_is_noop() -> None:
    end_request_span()

    assert not trace.get_current_span().get_span_context().is_valid


def test_request_span_starts_new_trace_without_traceparent() -> None:
    start_request_span([])
    try:
        first_ids = _current_ids()
    finally:
        end_request_span()
    start_request_span([("TRACEPARENT", "not-a-valid-header")])
    try:
        second_ids = _current_ids()
    finally:
        end_request_span()

    assert int(first_ids[0], 16) != 0
    assert first_ids[0] != second_ids[0]


def test_standard_format_includes_ids_inside_request(request_span: None) -> None:
    _, span_id = _current_ids()

    line = _standard_formatter().format(_record("hello"))

    assert line.endswith(f" INFO test [trace_id={TRACE_ID} span_id={span_id}] hello")


def test_standard_format_uses_zero_ids_outside_request() -> None:
    line = _standard_formatter().format(_record("hello"))

    assert line.endswith(" INFO test [trace_id=0 span_id=0] hello")


def test_standard_format_defaults_ids_for_records_without_them() -> None:
    record = logging.LogRecord("test", logging.INFO, __file__, 0, "hello", None, None)

    line = _standard_formatter().format(record)

    assert line.endswith(" INFO test [trace_id=0 span_id=0] hello")


def test_otlp_log_records_carry_request_ids_without_duplicate_attributes(request_span: None) -> None:
    exporter = InMemoryLogRecordExporter()
    provider = LoggerProvider()
    provider.add_log_record_processor(SimpleLogRecordProcessor(exporter))
    handler = CustomLoggingHandler(logger_provider=provider)
    _, span_id = _current_ids()

    handler.emit(_record("inside"))

    (log,) = exporter.get_finished_logs()
    assert trace.format_trace_id(log.log_record.trace_id) == TRACE_ID
    assert trace.format_span_id(log.log_record.span_id) == span_id
    assert not any(key.startswith("otel") for key in log.log_record.attributes or {})
