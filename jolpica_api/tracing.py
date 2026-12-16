"""Per-request trace context, so all logs from one request share a trace and span id.

No spans are exported: the tracer provider has no span processors, so spans exist only
to give log records (via the OTel LoggingHandler, which reads the current context) a
trace_id/span_id. The trace id is continued from the reverse proxy's ``traceparent``
header when present, so proxy and API logs for the same request share a trace id.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from opentelemetry import context, trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

_tracer = TracerProvider().get_tracer(__name__)
_propagator = TraceContextTextMapPropagator()


@dataclass(frozen=True)
class RequestSpan:
    span: trace.Span
    token: context.Token[context.Context]


def start_request_span(headers: Iterable[tuple[str, str]]) -> RequestSpan:
    """Start a span for a request and make it current until ``end_request_span``."""
    carrier = {name.lower(): value for name, value in headers}
    span = _tracer.start_span("request", context=_propagator.extract(carrier), kind=trace.SpanKind.SERVER)
    token = context.attach(trace.set_span_in_context(span))
    return RequestSpan(span=span, token=token)


def end_request_span(request_span: RequestSpan) -> None:
    context.detach(request_span.token)
    request_span.span.end()
