from __future__ import annotations

from opentelemetry.exporter.otlp.proto.grpc.metric_exporter import OTLPMetricExporter
from opentelemetry.metrics import Counter, Histogram
from opentelemetry.sdk.metrics import Counter as SdkCounter
from opentelemetry.sdk.metrics import Histogram as SdkHistogram
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import AggregationTemporality, PeriodicExportingMetricReader
from opentelemetry.sdk.resources import SERVICE_INSTANCE_ID, Resource

from jolpica_api.logging import RESOURCE, service_instance_id

# Global variables for lazy initialization
_meter_provider: MeterProvider | None = None
_request_counter: Counter | None = None
_duration_histogram: Histogram | None = None


def _initialize_metrics() -> None:
    """Initialize OpenTelemetry metrics provider and instruments.

    Authenticates with the OTEL_EXPORTER_OTLP_HEADERS environment variable
    with a value of "api-key=<LICENSE KEY>"
    """
    global _meter_provider, _request_counter, _duration_histogram

    if _meter_provider is not None:
        return

    # Create OTLP exporter (uses environment variables for configuration)
    # Cumulative counts from multiple workers are misread by New Relic as resets and dropped.
    exporter = OTLPMetricExporter(
        preferred_temporality={
            SdkCounter: AggregationTemporality.DELTA,
            SdkHistogram: AggregationTemporality.DELTA,
        }
    )

    # Create periodic exporting reader with 60-second interval
    reader = PeriodicExportingMetricReader(exporter, export_interval_millis=60000)

    # Create meter provider
    resource = RESOURCE.merge(Resource({SERVICE_INSTANCE_ID: service_instance_id()}))
    _meter_provider = MeterProvider(metric_readers=[reader], resource=resource)

    # Get meter for creating instruments
    meter = _meter_provider.get_meter("jolpica.api")

    # Create instruments
    _request_counter = meter.create_counter(
        name="api.requests",
        description="Total number of API requests",
        unit="1",
    )

    _duration_histogram = meter.create_histogram(
        name="api.request.duration",
        description="API request processing time",
        unit="ms",
    )


def get_request_counter() -> Counter:
    """Get the API request counter instrument."""
    if _request_counter is None:
        _initialize_metrics()
    if _request_counter is None:
        raise RuntimeError("_request_counter was not initialised")
    return _request_counter


def get_duration_histogram() -> Histogram:
    """Get the API request duration histogram instrument."""
    if _duration_histogram is None:
        _initialize_metrics()
    if _duration_histogram is None:
        raise RuntimeError("_duration_histogram was not initialised")
    return _duration_histogram


def shutdown_metrics() -> None:
    """Flush and stop the exporter so a recycled or stopped worker does not lose its last interval of counts."""
    if _meter_provider is not None:
        _meter_provider.shutdown()
