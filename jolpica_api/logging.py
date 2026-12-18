from __future__ import annotations

import logging
import logging.config
import re

from django.core.exceptions import SuspiciousOperation
from django.http.request import HttpRequest
from opentelemetry.exporter.otlp.proto.grpc._log_exporter import OTLPLogExporter
from opentelemetry.sdk._logs import LoggerProvider, LoggingHandler
from opentelemetry.sdk._logs.export import BatchLogRecordProcessor
from opentelemetry.sdk.resources import SERVICE_VERSION, Resource

from jolpica_api.version import VERSION

# Authenticates with the OTEL_EXPORTER_OTLP_HEADERS environment variable
# With a value of "api-key=<LICENSE KEY>"
logger_provider = LoggerProvider(resource=Resource.create({SERVICE_VERSION: VERSION}))
exporter = OTLPLogExporter()
logger_provider.add_log_record_processor(BatchLogRecordProcessor(exporter))

INTEGER_METADATA_KEYS = frozenset({"STATUS", "DURATION"})
# Keys emitted under their OpenTelemetry attribute names instead of ``request.<key>``.
# user.id is from the semantic conventions (a string); user.authentication.method is our own.
ATTRIBUTE_NAMES = {"USER_ID": "user.id", "AUTH_METHOD": "user.authentication.method"}
# Keys left out when the value is gunicorn's "-" placeholder, rather than logged as a fake value.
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
        return True

    @staticmethod
    def _get_attributes(record: logging.LogRecord):
        attributes = LoggingHandler._get_attributes(record)
        if isinstance(attributes, dict):
            request = attributes.get("request")
            if isinstance(request, HttpRequest):
                # opentelemetry.attributes.BoundedAttributes does not support HttpRequest
                # Split request into compatible types if present
                # This occurs when getting "Not Found" error
                del attributes["request"]
                attributes["request.host"] = request.headers.get("Host", "")
                attributes["request.path"] = request.path
                attributes["request.query_string"] = request.META.get("QUERY_STRING", "")
                attributes["request.method"] = request.method
                attributes["request.user_agent"] = request.headers.get("User-Agent", "")
                attributes["request.ip"] = request.META.get("X-Forwarded-For", request.META.get("REMOTE_ADDR", ""))
                if cf_worker := request.headers.get("CF-Worker"):
                    attributes["request.cf_worker"] = cf_worker
            status_code = attributes.get("status_code")
            if isinstance(status_code, int):
                attributes["request.status"] = status_code

        return attributes


LOG_CONFIG = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "standard": {"format": "%(asctime)s %(levelname)s %(name)s %(message)s"},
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
