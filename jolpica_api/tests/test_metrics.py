from __future__ import annotations

import os
from collections.abc import Iterator

import pytest
from opentelemetry.sdk.metrics.export import AggregationTemporality

from jolpica_api import logging as logging_module
from jolpica_api import metrics
from jolpica_api.logging import service_instance_id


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


def test_shutdown_without_initialisation_is_noop() -> None:
    metrics.shutdown_metrics()


def test_metrics_and_logs_share_service_instance_id() -> None:
    metrics._initialize_metrics()
    assert metrics._meter_provider is not None
    metric_id = metrics._meter_provider._sdk_config.resource.attributes["service.instance.id"]
    assert metric_id == service_instance_id()
    assert logging_module.RESOURCE.attributes["service.instance.id"] == metric_id
    metrics.shutdown_metrics()


def test_service_instance_id_differs_in_forked_child() -> None:
    parent_id = service_instance_id()
    read, write = os.pipe()
    pid = os.fork()
    if pid == 0:
        os.write(write, service_instance_id().encode())
        os._exit(0)
    os.waitpid(pid, 0)
    child_id = os.read(read, 64).decode()
    assert child_id != parent_id
    assert service_instance_id() == parent_id
