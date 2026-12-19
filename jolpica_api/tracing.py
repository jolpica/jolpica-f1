"""Per-request spans that give logs shared trace/span ids. Nothing is exported (no span processors)."""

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
    carrier = {name.lower(): value for name, value in headers}
    span = _tracer.start_span("request", context=_propagator.extract(carrier), kind=trace.SpanKind.SERVER)
    token = context.attach(trace.set_span_in_context(span))
    return RequestSpan(span=span, token=token)


def end_request_span(request_span: RequestSpan) -> None:
    context.detach(request_span.token)
    request_span.span.end()
