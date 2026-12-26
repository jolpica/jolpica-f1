from __future__ import annotations

from collections.abc import Iterator

import pytest
from opentelemetry.sdk.metrics.export import AggregationTemporality

from jolpica_api import metrics


@pytest.fixture(autouse=True)
def reset_metrics() -> Iterator[None]:
    metrics._meter_provider = None
    metrics._request_counter = None
    metrics._duration_histogram = None
    yield
    metrics._meter_provider = None
    metrics._request_counter = None
    metrics._duration_histogram = None


def test_exporter_uses_delta_temporality(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict = {}

    class FakeExporter:
        def __init__(self, **kwargs):
            captured.update(kwargs)
            self._preferred_temporality = kwargs["preferred_temporality"]
            self._preferred_aggregation = {}

        def export(self, *args, **kwargs): ...
        def force_flush(self, *args, **kwargs):
            return True

        def shutdown(self, *args, **kwargs): ...

    monkeypatch.setattr(metrics, "OTLPMetricExporter", FakeExporter)
    metrics.get_request_counter()
    assert set(captured["preferred_temporality"].values()) == {AggregationTemporality.DELTA}
    metrics.shutdown_metrics()


def test_each_initialisation_gets_distinct_instance_id(monkeypatch: pytest.MonkeyPatch) -> None:
    ids = []
    for _ in range(2):
        metrics._meter_provider = None
        metrics._initialize_metrics()
        assert metrics._meter_provider is not None
        ids.append(metrics._meter_provider._sdk_config.resource.attributes["service.instance.id"])
        metrics.shutdown_metrics()
    assert ids[0] != ids[1]


def test_shutdown_without_initialisation_is_noop() -> None:
    metrics.shutdown_metrics()
