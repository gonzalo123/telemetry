# Architecture Decision Records

This document captures key architectural decisions made in this telemetry library. Each decision is documented with context, reasoning, and implications.

---

## ADR-001: Use OpenTelemetry Instead of AWS X-Ray SDK Directly

**Status**: Accepted

**Context**

We need distributed tracing for our Python applications deployed on AWS, with X-Ray as the tracing backend.

**Decision**

Use OpenTelemetry SDK with OTLP exporter instead of AWS X-Ray SDK directly.

**Rationale**

- **Vendor neutrality**: OpenTelemetry is vendor-agnostic. We can switch to Jaeger, Zipkin, or other backends without changing application code.
- **Better instrumentation ecosystem**: OpenTelemetry has more mature auto-instrumentation libraries for popular frameworks (Flask, FastAPI, httpx, requests, psycopg).
- **Industry standard**: OpenTelemetry is CNCF standard, better long-term support and community.
- **Flexibility**: Can export to multiple backends simultaneously (X-Ray + DataDog, for example).

**Consequences**

- Requires OTLP Collector as middleware (additional infrastructure component).
- Slightly more complex setup compared to direct X-Ray SDK.
- Better decoupling between application and observability backend.

---

## ADR-002: Implement Adaptive Sampling (Error-First Strategy)

**Status**: Accepted

**Context**

Production tracing at 100% sampling rate is expensive. Fixed sampling rates risk missing critical errors.

**Decision**

Implement custom `ErrorAwareBatchSpanProcessor` that:
- Exports 100% of spans with errors
- Samples normal operations at configurable rate (default 5%)

**Rationale**

- **Cost optimization**: Reduces trace volume by ~95% while maintaining observability for what matters.
- **Error visibility**: Every error is captured and traceable, critical for production debugging.
- **Deterministic sampling**: Using `trace_id % 100` ensures consistent sampling across distributed traces.
- **Configurable**: Sampling rate can be adjusted per environment (e.g., 10% in staging, 5% in production).

**Consequences**

- Custom processor adds code complexity compared to default BatchSpanProcessor.
- Requires careful testing to ensure error detection works correctly.
- Production metrics: ~90% cost reduction with 100% error coverage (validated in 1M req/day API).

---

## ADR-003: Use OTLP Collector as Sidecar Instead of Direct Export

**Status**: Accepted

**Context**

Applications need to send traces to AWS X-Ray. Could export directly or use OTLP Collector as middleware.

**Decision**

Use OpenTelemetry Collector as sidecar (Docker container) between application and X-Ray.

**Rationale**

- **Security**: AWS credentials stay in collector, not in application code.
- **Buffering**: Collector handles batching and retry logic, application doesn't worry about export failures.
- **Flexibility**: Can add processors (sampling, filtering, enrichment) without changing application code.
- **Multiple exporters**: Easy to send traces to multiple backends (X-Ray + logging for local debugging).
- **Resource isolation**: Export overhead (CPU/memory for serialization) happens in collector, not application.

**Consequences**

- Additional infrastructure component to deploy and monitor.
- Slightly higher latency (local HTTP call to collector instead of direct export).
- Requires Docker/container orchestration for deployment.

---

## ADR-004: Manual Instrumentation Only by Default

**Status**: Accepted

**Context**

OpenTelemetry supports auto-instrumentation of popular libraries. Should this be enabled by default?

**Decision**

**Manual instrumentation only** by default. When `setup_telemetry()` is called without the `instrumentors` parameter (or with `instrumentors=None` or `instrumentors=[]`), only manual instrumentation APIs are available:
- `trace_operation()` context manager
- `add_span_event()` function
- `set_span_attribute()` function

Users must **explicitly pass instrumentor classes** to enable automatic instrumentation.

**Rationale**

- **Explicit is better than implicit**: Developers know exactly what's being traced.
- **Performance control**: Auto-instrumentation adds overhead. Let users opt-in per library.
- **Flexibility**: Different services need different instrumentors (Flask vs FastAPI, requests vs httpx).
- **Avoids surprises**: No unexpected trace spans or performance impact without developer awareness.
- **Zero overhead when unused**: If you only need manual tracing, you pay zero cost for unused instrumentors.

**Usage Pattern**:
```python
# Manual instrumentation only (default)
setup_telemetry(
    environment="production",
    service_name="my-api",
    xray_enabled=True,
    otlp_endpoint="http://localhost:4318",
    sampling_rate=0.05,
)
# Only trace_operation(), add_span_event(), set_span_attribute() available

# With explicit instrumentors
setup_telemetry(
    environment="production",
    service_name="my-api",
    xray_enabled=True,
    otlp_endpoint="http://localhost:4318",
    sampling_rate=0.05,
    instrumentors=[
        ThreadingInstrumentor,
        RequestsInstrumentor,
    ]
)
```

**Special Case: Flask**

`FlaskInstrumentor` cannot be passed in the `instrumentors` list. It requires a separate call to `.instrument_app(app)`:

```python
setup_telemetry(
    instrumentors=[ThreadingInstrumentor, RequestsInstrumentor]
)
FlaskInstrumentor().instrument_app(app)  # Separate call required
```

**Consequences**

- Slightly more verbose setup code for users who need auto-instrumentation.
- Users must understand which instrumentors they need (documentation critical).
- Better performance characteristics (no unused instrumentation).
- Clear separation between manual and automatic tracing.

---

## ADR-005: Threading Instrumentation is Mandatory for Multi-Threaded Apps

**Status**: Accepted

**Context**

Flask, Celery, and other frameworks use background threads. Trace context must propagate to threads.

**Decision**

Strongly recommend (document as critical) including `ThreadingInstrumentor` when using multi-threaded frameworks.

**Rationale**

- **Context propagation**: Without threading instrumentation, spans in background threads lose parent context.
- **Broken traces**: Async operations appear as disconnected spans in X-Ray instead of showing relationships.
- **Common mistake**: Easy to forget, hard to debug when traces look wrong.

**Consequences**

- Must be first instrumentor in the list (to wrap thread creation before other instrumentors).
- Documentation must clearly highlight this requirement.
- Consider making it default for Flask/Celery setups (trade-off with ADR-004).

---

## ADR-006: Use Pydantic for Runtime Validation

**Status**: Accepted

**Context**

Need structured configuration and data validation. Python offers dataclasses, Pydantic BaseModel, and function decorators for validation.

**Decision**

Use Pydantic throughout the codebase:
1. **Pydantic models** (`BaseModel`) for structured data (configuration, domain entities)
2. **Pydantic `@validate_call`** decorator for function parameter validation

**Implementation**

```python
from pydantic import BaseModel, Field, validate_call
from typing import Annotated

class Conf(BaseModel):
    XRAY_ENABLED: bool = False

@validate_call
def setup_telemetry(
    environment: str,
    service_name: str,
    xray_enabled: bool,
    otlp_endpoint: str,
    sampling_rate: Annotated[float, Field(ge=0.0, le=1.0)] = 0.05,
    instrumentors: list[type[BaseInstrumentor]] | None = None,
) -> None:
    # Function implementation
    pass
```

**Rationale**

- **Runtime validation**: Pydantic validates data at runtime, catches configuration errors early.
- **Type coercion**: Automatically converts compatible types (e.g., "0.05" string to 0.05 float).
- **Better error messages**: Clear validation errors instead of cryptic TypeErrors.
  - Example: `ValidationError: sampling_rate must be >= 0.0 and <= 1.0`
- **Constraint validation**: Use `Field(ge=0.0, le=1.0)` for range validation, no manual checks needed.
- **JSON serialization**: Built-in `.model_dump()` and `.model_validate()` methods.
- **Ecosystem integration**: FastAPI, LangChain, and modern Python libraries use Pydantic.

**Consequences**

- Additional dependency (Pydantic).
- Slightly slower than dataclasses (validation overhead), negligible for configuration objects.
- Better developer experience and error handling.
- Function calls with invalid parameters fail immediately with clear error messages.

---

## ADR-007: Idempotent Telemetry Setup

**Status**: Accepted

**Context**

In complex applications, `setup_telemetry()` might be called multiple times (e.g., imported by multiple modules, reloaded during development, or called in tests).

**Decision**

Use a global `telemetry_initialized` flag to make `setup_telemetry()` idempotent. Subsequent calls after the first are no-ops with a warning log.

**Implementation**

```python
telemetry_initialized = False

def setup_telemetry(...):
    global telemetry_initialized
    if telemetry_initialized:
        logger.warning("Telemetry already initialized, skipping setup.")
        return

    # Setup logic here

    telemetry_initialized = True
```

**Rationale**

- **Prevents duplicate setup**: Multiple TracerProviders or span processors cause undefined behavior.
- **Safe for module imports**: Can safely import telemetry setup in multiple modules.
- **Development-friendly**: Hot reloading doesn't cause re-initialization errors.
- **Explicit over silent failure**: Logs a warning so developers know the second call was ignored.

**Consequences**

- Global state (acceptable for singleton resources like telemetry).
- Cannot reconfigure telemetry after first setup (would require process restart).
- Tests must reset global state if they need to test different configurations.

---

## ADR-008: OTLP Collector Health Check at Startup

**Status**: Accepted

**Context**

Applications might start before the OTLP collector is ready, or the collector might be misconfigured.

**Decision**

Perform a non-blocking health check when `setup_telemetry()` is called:
- Try to reach `{otlp_endpoint}/health` with a 2-second timeout
- Log success or warning, but **never fail startup**
- Continue with telemetry setup regardless of collector availability

**Implementation**

```python
try:
    _ = requests.get(f"{otlp_endpoint}/health", timeout=2)
    logger.info(f"OTLP collector reachable: {otlp_endpoint}")
except Exception as e:
    logger.warning(f"OTLP collector not reachable: {e}")

# Continue with setup regardless
```

**Rationale**

- **Early warning**: Developers know immediately if collector is unreachable.
- **Non-blocking**: Application startup doesn't depend on collector availability.
- **Fail gracefully**: Spans are buffered locally; collector can start later.
- **Production-safe**: Telemetry issues don't prevent application from running.

**Consequences**

- Adds ~2 seconds to startup if collector is unreachable (timeout).
- Health check endpoint must be available on collector (standard OTLP collectors provide this).
- False positives possible (collector reachable at startup, fails later).

---

## Future Considerations

### Sampling Strategy Evolution

Current adaptive sampling is simple (trace_id modulo). Could evolve to:
- Per-endpoint sampling rates
- Latency-based sampling (sample slow requests more aggressively)
- Rate limiting per trace group

### Multi-Backend Support

OpenTelemetry allows multiple exporters. Could simultaneously export to:
- X-Ray for AWS ecosystem integration
- Local Jaeger for development debugging
- DataDog or New Relic for unified observability

### Metrics and Logs Integration

OpenTelemetry supports metrics and logs. Future versions could provide unified observability:
- Metrics: Request rates, latencies, error rates
- Logs: Structured logging with trace context
- Traces: Current implementation

---

## References

- [OpenTelemetry Python Docs](https://opentelemetry.io/docs/instrumentation/python/)
- [AWS X-Ray with OpenTelemetry](https://docs.aws.amazon.com/xray/latest/devguide/xray-otel.html)
- [OTLP Collector Configuration](https://opentelemetry.io/docs/collector/configuration/)
