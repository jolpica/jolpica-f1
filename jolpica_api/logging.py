from __future__ import annotations

import logging
import logging.config
import os
import re

from django.core.exceptions import SuspiciousOperation
from django.http.request import HttpRequest
from opentelemetry.exporter.otlp.proto.grpc.log_exporter import OTLPLogExporter
from opentelemetry.instrumentation.logging import LoggingInstrumentor
from opentelemetry.instrumentation.logging.handler import LoggingHandler
from opentelemetry.sdk.logs import LoggerProvider
from opentelemetry.sdk.logs.export import BatchLogRecordProcessor
from opentelemetry.sdk.resources import DEPLOYMENT_ENVIRONMENT, SERVICE_VERSION, Resource

from jolpica_api.version import VERSION

# Same attributes as the Caddy access logs (see otel/config.yaml in jolpica-f1-deploy).
RESOURCE = Resource.create(
    {
        SERVICE_VERSION: VERSION,
        # Read directly, as settings imports this module. Default matches settings.DEPLOYMENT_ENV.
        DEPLOYMENT_ENVIRONMENT: os.environ.get("DEPLOYMENT_ENV", "LOCAL"),
    }
)
logger_provider = LoggerProvider(resource=RESOURCE)
# Authenticates with the OTEL_EXPORTER_OTLP_HEADERS environment variable
# With a value of "api-key=<LICENSE KEY>"
exporter = OTLPLogExporter()
logger_provider.add_log_record_processor(BatchLogRecordProcessor(exporter))

# Adds otelTraceID/otelSpanID to every record for the console format; the OTLP handler leaves them
# out of attributes, as OTLP logs carry trace context in their own fields. Handler auto-setup is off
# (CustomLoggingHandler is configured in LOG_CONFIG) and so is basicConfig, so logs aren't duplicated.
LoggingInstrumentor().instrument(
    inject_trace_context=True,
    set_logging_format=False,
    enable_log_auto_instrumentation=False,
)

INTEGER_METADATA_KEYS = frozenset({"STATUS", "DURATION"})
ATTRIBUTE_NAMES = {
    "USER_ID": "user.id",
    "AUTH_METHOD": "user.authentication.method",
    "VARY": "response.vary",
}
# Keys left out when the value is gunicorn's "-" placeholder.
OMIT_IF_ABSENT_KEYS = frozenset({"USER_ID", "AUTH_METHOD"})


class GunicornMetadataFilter(logging.Filter):
    """Extract metadata from gunicorn logs using delimiters.

    Expected format: <log message> ||KEY1:value1||KEY2:value2||
    Each pair is set on the record as a ``request.<key>`` attribute (or the name in
    ``ATTRIBUTE_NAMES``), which
    LoggingHandler emits directly as an OTel attribute, and removed from the
    message for clean output.
    """

    # Matches the trailing run of ||KEY:value|| pairs (value may be empty).
    METADATA_PATTERN = re.compile(r"(?:\|\|\w+:[^|]*\|\|)+$")
    PAIR_PATTERN = re.compile(r"\|\|(\w+):([^|]*)\|\|")

    @staticmethod
    def _convert_value(key: str, value: str) -> str | int:
        if key in INTEGER_METADATA_KEYS and value.isdecimal():
            return int(value)
        return value

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        match = self.METADATA_PATTERN.search(message)
        if match:
            for key, value in self.PAIR_PATTERN.findall(match.group()):
                if key in OMIT_IF_ABSENT_KEYS and value == "-":
                    continue
                name = ATTRIBUTE_NAMES.get(key, f"request.{key.lower()}")
                setattr(record, name, self._convert_value(key, value))
            # record.msg now holds the already-formatted line; clear args so a later
            # getMessage() does not attempt %-formatting against stale args.
            record.msg = message[: match.start()]
            record.args = None
        return True


class CustomLoggingHandler(LoggingHandler):
    def filter(self, record: logging.LogRecord) -> bool:
        if record.exc_info:
            exc_value = record.exc_info[1]
            if isinstance(exc_value, SuspiciousOperation):
                return False
        self._flatten_request(record)
        return True

    @staticmethod
    def _flatten_request(record: logging.LogRecord) -> None:
        """Replace Django's ``request`` record attribute with OTel-compatible ones.

        LoggingHandler copies every record attribute into the OTel log record, and
        HttpRequest is not a valid attribute type. Django attaches it when logging
        e.g. "Not Found" errors, so split it into primitive ``request.*`` attributes.
        """
        request = getattr(record, "request", None)
        if isinstance(request, HttpRequest):
            delattr(record, "request")
            setattr(record, "request.host", request.headers.get("Host", ""))
            setattr(record, "request.path", request.path)
            setattr(record, "request.query_string", request.META.get("QUERY_STRING", ""))
            setattr(record, "request.method", request.method)
            setattr(record, "request.user_agent", request.headers.get("User-Agent", ""))
            setattr(record, "request.ip", request.META.get("X-Forwarded-For", request.META.get("REMOTE_ADDR", "")))
            if cf_worker := request.headers.get("CF-Worker"):
                setattr(record, "request.cf_worker", cf_worker)
            if cf_ray := request.headers.get("CF-Ray"):
                setattr(record, "request.cf_ray", cf_ray)
        status_code = getattr(record, "status_code", None)
        if isinstance(status_code, int):
            setattr(record, "request.status", status_code)


LOG_CONFIG = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "standard": {
            "format": (
                "%(asctime)s %(levelname)s %(name)s [trace_id=%(otelTraceID)s span_id=%(otelSpanID)s] %(message)s"
            ),
            # For records created before LoggingInstrumentor added its record factory.
            "defaults": {"otelTraceID": "0", "otelSpanID": "0"},
        },
    },
    "filters": {
        "gunicorn_metadata": {
            "()": "jolpica_api.logging.GunicornMetadataFilter",
        },
    },
    "handlers": {
        "console": {"level": "DEBUG", "class": "logging.StreamHandler", "formatter": "standard"},
        "otlp": {
            "class": "jolpica_api.logging.CustomLoggingHandler",
            "logger_provider": logger_provider,
        },
    },
    "root": {
        "handlers": ["console", "otlp"],
        "level": "INFO",
    },
    "loggers": {
        "gunicorn.access": {
            "filters": ["gunicorn_metadata"],
            "propagate": True,
        },
        "gunicorn.error": {
            "propagate": True,
        },
    },
}
