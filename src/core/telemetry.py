import logging
from contextlib import contextmanager
from typing import Annotated, Any, Optional


from pydantic import BaseModel, Field, validate_call
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.instrumentor import BaseInstrumentor
from opentelemetry.propagate import set_global_textmap
from opentelemetry.propagators.aws import AwsXRayPropagator
from opentelemetry.sdk.extension.aws.trace import AwsXRayIdGenerator
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace import Status, StatusCode
import atexit
import requests

logger = logging.getLogger(__name__)


class Conf(BaseModel):
    XRAY_ENABLED: bool = False


conf = Conf()


def shutdown_telemetry():
    """Flush pending spans on shutdown."""
    provider = trace.get_tracer_provider()
    if hasattr(provider, "shutdown"):
        provider.shutdown()
        logger.info("Telemetry shutdown: spans flushed")


def get_tracer(name: str = __name__) -> trace.Tracer:
    """Get a tracer instance for manual instrumentation.

    Args:
        name: Name of the tracer (usually __name__)

    Returns:
        Tracer instance, or no-op tracer if telemetry is disabled
    """
    return trace.get_tracer(name)


@contextmanager
def trace_operation(
    operation_name: str,
    attributes: Optional[dict[str, Any]] = None,
    tracer_name: str = __name__,
):
    """Context manager for tracing an operation.

    Example:
        with trace_operation("process_document", {"doc_id": "123"}):
            process_document(doc_id)

    Args:
        operation_name: Name of the operation being traced
        attributes: Optional attributes to add to the span
        tracer_name: Name of the tracer to use
    """
    xray_enabled = conf.XRAY_ENABLED
    if not xray_enabled:
        # No-op context manager when tracing is disabled
        yield None
        return

    tracer = trace.get_tracer(tracer_name)

    with tracer.start_as_current_span(operation_name) as span:
        if attributes:
            for key, value in attributes.items():
                # Convert value to string if not primitive type
                if isinstance(value, (str, int, float, bool)):
                    span.set_attribute(key, value)
                else:
                    span.set_attribute(key, str(value))

        try:
            yield span
        except Exception as e:
            span.set_attribute("error", True)
            span.set_attribute("error.type", type(e).__name__)
            span.set_attribute("error.message", str(e))
            span.set_status(Status(StatusCode.ERROR, str(e)))
            raise


def add_span_event(event_name: str, attributes: Optional[dict[str, Any]] = None):
    """Add an event to the current span.

    Args:
        event_name: Name of the event
        attributes: Optional attributes for the event
    """
    span = trace.get_current_span()
    if span and span.is_recording():
        span.add_event(event_name, attributes or {})


def set_span_attribute(key: str, value: Any):
    """Set an attribute on the current span.

    Args:
        key: Attribute key
        value: Attribute value
    """
    span = trace.get_current_span()
    if span and span.is_recording():
        if isinstance(value, (str, int, float, bool)):
            span.set_attribute(key, value)
        else:
            span.set_attribute(key, str(value))


class ErrorAwareBatchSpanProcessor(BatchSpanProcessor):
    """
    Span processor with adaptive sampling:
    - Always exports spans with errors (100% coverage)
    - Samples other spans based on configured ratio
    """

    @validate_call
    def __init__(
        self,
        exporter,
        sampling_rate: Annotated[float, Field(ge=0.0, le=1.0)] = 0.05,
        **kwargs,
    ):
        super().__init__(exporter, **kwargs)
        self.sampling_rate = sampling_rate
        logger.info(
            f"ErrorAwareBatchSpanProcessor: errors=100%, normal={sampling_rate * 100:.0f}%"
        )

    def on_end(self, span: ReadableSpan) -> None:
        """Called when span ends. Decide whether to export based on status and sampling rate."""
        # Always export spans with errors
        if span.status.status_code == StatusCode.ERROR:
            logger.debug(f"Exporting error span: {span.name}")
            super().on_end(span)
            return

        # For non-errors, apply sampling rate using trace_id for consistency
        trace_id = span.get_span_context().trace_id
        # Use modulo to get deterministic sampling based on trace_id
        if (trace_id % 100) < int(self.sampling_rate * 100):
            super().on_end(span)


telemetry_initialized = False


@validate_call
def setup_telemetry(
    environment: str,
    service_name: str,
    xray_enabled: bool,
    otlp_endpoint: str,
    sampling_rate: Annotated[float, Field(ge=0.0, le=1.0)] = 0.05,
    instrumentors: list[type[BaseInstrumentor]] | None = None,
) -> None:
    """Initialize OpenTelemetry tracing with adaptive sampling.

    Adaptive Sampling Strategy:
    - Errors: 100% (always exported)
    - Normal operations: configurable ratio (default 5%)

    Instrumentation:
    By default, only manual instrumentation is enabled (trace_operation, add_span_event, etc.).
    To enable automatic instrumentation, explicitly pass instrumentor classes.

    Commonly used instrumentors:
    - ThreadingInstrumentor: Thread context propagation (CRITICAL for multi-threaded apps)
    - FlaskInstrumentor: Flask web framework incoming requests
    - RequestsInstrumentor: Outgoing HTTP calls via requests library
    - HTTPXClientInstrumentor: Outgoing HTTP calls via httpx library
    - PsycopgInstrumentor: PostgreSQL database queries

    Args:
        environment: Deployment environment
        service_name: Service name
        xray_enabled: Enable X-Ray tracing
        otlp_endpoint: OTLP collector endpoint
        sampling_rate: Base sampling rate for non-error spans (0.0-1.0)
        instrumentors: List of instrumentor classes to enable.
            If None or [], only manual instrumentation is available.
            Pass list of instrumentor classes for automatic instrumentation.

    Raises:
        ValidationError: If sampling_rate is not in range [0.0, 1.0]
    """

    global telemetry_initialized
    if telemetry_initialized:
        logger.warning("Telemetry already initialized, skipping setup.")
        return

    if not xray_enabled:
        logger.info("X-Ray/OpenTelemetry disabled (XRAY_ENABLED=False)")
        return

    logger.info(
        f"Initializing OpenTelemetry: service={service_name}, endpoint={otlp_endpoint}"
    )
    try:
        _ = requests.get(f"{otlp_endpoint}/health", timeout=2)
        logger.info(f"OTLP collector reachable: {otlp_endpoint}")
    except Exception as e:
        logger.warning(f"OTLP collector not reachable: {e}")

    # Set up AWS X-Ray propagator for trace context
    set_global_textmap(AwsXRayPropagator())

    # Create resource with service name
    resource = Resource.create(
        {
            "service.name": service_name,
            "deployment.environment": environment,
        }
    )

    # Configure tracer provider
    provider = TracerProvider(resource=resource, id_generator=AwsXRayIdGenerator())

    # Configure OTLP exporter with error-aware sampling
    otlp_exporter = OTLPSpanExporter(
        endpoint=f"{otlp_endpoint}/v1/traces",
        timeout=10,
    )

    processor = ErrorAwareBatchSpanProcessor(
        otlp_exporter,
        sampling_rate=sampling_rate,
        max_queue_size=2048,
        max_export_batch_size=512,
    )
    provider.add_span_processor(processor)

    # Set as global tracer provider
    trace.set_tracer_provider(provider)

    # Use empty list if none provided (manual instrumentation only)
    if instrumentors is None:
        instrumentors = []

    # Apply instrumentation
    for InstrumentorClass in instrumentors:
        try:
            InstrumentorClass().instrument()
            logger.debug(f"{InstrumentorClass.__name__} enabled")
        except Exception as e:
            logger.warning(f"{InstrumentorClass.__name__} failed: {e}")

    atexit.register(shutdown_telemetry)

    if instrumentors:
        instrumentor_names = [i.__name__ for i in instrumentors]
        logger.info(
            f"OpenTelemetry initialized with instrumentors: {', '.join(instrumentor_names)}"
        )
    else:
        logger.info("OpenTelemetry initialized with manual instrumentation only")
    conf.XRAY_ENABLED = xray_enabled
    telemetry_initialized = True
