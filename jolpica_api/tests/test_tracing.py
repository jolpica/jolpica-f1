from __future__ import annotations

import logging

from opentelemetry import trace
from opentelemetry.sdk._logs import LoggerProvider
from opentelemetry.sdk._logs.export import InMemoryLogRecordExporter, SimpleLogRecordProcessor

from jolpica_api.logging import CustomLoggingHandler, TraceContextFormatter
from jolpica_api.tracing import end_request_span, start_request_span

TRACE_ID = "4bf92f3577b34da6a3ce929d0e0e4736"
PARENT_SPAN_ID = "00f067aa0ba902b7"
TRACEPARENT = f"00-{TRACE_ID}-{PARENT_SPAN_ID}-01"


def _current_ids() -> tuple[str, str]:
    span_context = trace.get_current_span().get_span_context()
    return trace.format_trace_id(span_context.trace_id), trace.format_span_id(span_context.span_id)


def test_request_span_continues_proxy_trace_with_new_span() -> None:
    request_span = start_request_span([("TRACEPARENT", TRACEPARENT), ("HOST", "api.jolpi.ca")])
    try:
        trace_id, span_id = _current_ids()
    finally:
        end_request_span(request_span)

    assert trace_id == TRACE_ID
    assert span_id != PARENT_SPAN_ID
    assert not trace.get_current_span().get_span_context().is_valid


def test_request_span_starts_new_trace_without_traceparent() -> None:
    first = start_request_span([])
    try:
        first_ids = _current_ids()
    finally:
        end_request_span(first)
    second = start_request_span([("TRACEPARENT", "not-a-valid-header")])
    try:
        second_ids = _current_ids()
    finally:
        end_request_span(second)

    assert int(first_ids[0], 16) != 0
    assert first_ids[0] != second_ids[0]


def _record(message: str) -> logging.LogRecord:
    return logging.LogRecord("test", logging.INFO, __file__, 0, message, None, None)


def test_formatter_appends_ids_inside_request() -> None:
    formatter = TraceContextFormatter("%(levelname)s %(message)s")
    request_span = start_request_span([("TRACEPARENT", TRACEPARENT)])
    try:
        _, span_id = _current_ids()
        line = formatter.format(_record("hello"))
    finally:
        end_request_span(request_span)

    assert line == f"INFO hello trace_id={TRACE_ID} span_id={span_id}"


def test_formatter_leaves_message_outside_request() -> None:
    formatter = TraceContextFormatter("%(levelname)s %(message)s")

    assert formatter.format(_record("hello")) == "INFO hello"


def test_otlp_log_records_carry_request_ids() -> None:
    exporter = InMemoryLogRecordExporter()
    provider = LoggerProvider()
    provider.add_log_record_processor(SimpleLogRecordProcessor(exporter))
    handler = CustomLoggingHandler(logger_provider=provider)

    request_span = start_request_span([("TRACEPARENT", TRACEPARENT)])
    try:
        _, span_id = _current_ids()
        handler.emit(_record("inside"))
    finally:
        end_request_span(request_span)

    (log,) = exporter.get_finished_logs()
    assert trace.format_trace_id(log.log_record.trace_id) == TRACE_ID
    assert trace.format_span_id(log.log_record.span_id) == span_id
