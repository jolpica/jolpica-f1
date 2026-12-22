"""Per-request spans that give logs shared trace/span ids. Nothing is exported (no span processors)."""

from __future__ import annotations

from collections.abc import Iterable
from contextvars import ContextVar
from dataclasses import dataclass

from opentelemetry import context, trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

_tracer = TracerProvider().get_tracer(__name__)
_propagator = TraceContextTextMapPropagator()


@dataclass(frozen=True)
class _RequestSpan:
    span: trace.Span
    token: context.Token[context.Context]


# Gunicorn runs pre_request and post_request on the request's thread, so this holds the span between them.
_request_span: ContextVar[_RequestSpan | None] = ContextVar("request_span", default=None)


def start_request_span(headers: Iterable[tuple[str, str]]) -> None:
    carrier = {name.lower(): value for name, value in headers}
    span = _tracer.start_span("request", context=_propagator.extract(carrier), kind=trace.SpanKind.SERVER)
    token = context.attach(trace.set_span_in_context(span))
    _request_span.set(_RequestSpan(span=span, token=token))


def end_request_span() -> None:
    request_span = _request_span.get()
    if request_span is None:
        return
    _request_span.set(None)
    context.detach(request_span.token)
    request_span.span.end()
