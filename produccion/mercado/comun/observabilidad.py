"""OpenTelemetry: trazas y métricas al colector, si `OTEL_EXPORTER_OTLP_ENDPOINT` lo dice.

El framework solo necesita la API de OpenTelemetry
(`REMOTE_MODEL_INSTRUMENTATION = "remote_framework.otel.OpenTelemetryInstrumentation"`);
el SDK y el exportador son de la aplicación, que es quien sabe a dónde van.
Sin la variable, no se exporta nada y los spans se descartan.
"""

from __future__ import annotations

import os


def configurar(servicio: str) -> None:
    destino = os.environ.get('OTEL_EXPORTER_OTLP_ENDPOINT')
    if not destino:
        return
    from opentelemetry import metrics, trace
    from opentelemetry.exporter.otlp.proto.grpc.metric_exporter import OTLPMetricExporter
    from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.metrics import MeterProvider
    from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    recurso = Resource.create({'service.name': servicio,
                               'service.namespace': 'mercado',
                               'deployment.environment': os.environ.get('MERCADO_ENTORNO',
                                                                        'local')})
    trazas = TracerProvider(resource=recurso)
    trazas.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=destino,
                                                                  insecure=True)))
    trace.set_tracer_provider(trazas)
    # Jaeger no recibe métricas: van aparte, a un colector o a Prometheus,
    # solo si el despliegue lo dice.
    destino_metricas = os.environ.get('OTEL_EXPORTER_OTLP_METRICS_ENDPOINT')
    if not destino_metricas:
        return
    lector = PeriodicExportingMetricReader(OTLPMetricExporter(endpoint=destino_metricas,
                                                              insecure=True),
                                           export_interval_millis=10_000)
    metrics.set_meter_provider(MeterProvider(resource=recurso, metric_readers=[lector]))
