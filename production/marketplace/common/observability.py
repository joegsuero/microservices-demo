"""OpenTelemetry: traces and metrics to the collector, if `OTEL_EXPORTER_OTLP_ENDPOINT` says so.

The framework only needs the OpenTelemetry API
(`REMOTE_MODEL_INSTRUMENTATION = "remote_framework.otel.OpenTelemetryInstrumentation"`);
the SDK and the exporter belong to the application, which is what knows where
they go. Without the variable, nothing is exported and spans are dropped.
"""

from __future__ import annotations

import os


def configure(service: str) -> None:
    target = os.environ.get('OTEL_EXPORTER_OTLP_ENDPOINT')
    if not target:
        return
    from opentelemetry import metrics, trace
    from opentelemetry.exporter.otlp.proto.grpc.metric_exporter import OTLPMetricExporter
    from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.metrics import MeterProvider
    from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    resource = Resource.create({'service.name': service,
                                'service.namespace': 'marketplace',
                                'deployment.environment': os.environ.get(
                                    'MARKETPLACE_ENVIRONMENT', 'local')})
    tracer_provider = TracerProvider(resource=resource)
    tracer_provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=target,
                                                                           insecure=True)))
    trace.set_tracer_provider(tracer_provider)
    # Jaeger doesn't take metrics: they go elsewhere, to a collector or to
    # Prometheus, only if the deployment says so.
    metrics_target = os.environ.get('OTEL_EXPORTER_OTLP_METRICS_ENDPOINT')
    if not metrics_target:
        return
    reader = PeriodicExportingMetricReader(OTLPMetricExporter(endpoint=metrics_target,
                                                              insecure=True),
                                           export_interval_millis=10_000)
    metrics.set_meter_provider(MeterProvider(resource=resource, metric_readers=[reader]))
