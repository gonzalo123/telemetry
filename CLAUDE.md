# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

Telemetry library for distributed tracing using OpenTelemetry and AWS X-Ray. Provides adaptive sampling (100% error traces, configurable sampling for normal operations) and automatic instrumentation for HTTP clients, threading, and databases.

## Setup and Development

### Environment Setup
```bash
# Install dependencies using Poetry
poetry install

# Activate virtual environment
poetry shell
```

### Project uses Poetry for dependency management
- Python 3.13+
- Dependencies managed in pyproject.toml
- Virtual environment in ./venv/

## Architecture

### Core Components

**src/core/telemetry.py** - Main telemetry module with three key components:

1. **Setup and Configuration** (`setup_telemetry()`)
   - Initializes OpenTelemetry with AWS X-Ray integration
   - Configures OTLP exporter endpoint
   - Sets up automatic instrumentation for: Threading, Psycopg (PostgreSQL), HTTPx, Requests
   - Uses AWS X-Ray ID Generator and propagator for trace context
   - Registers shutdown handler to flush pending spans

2. **Adaptive Sampling** (`ErrorAwareBatchSpanProcessor`)
   - Custom BatchSpanProcessor that implements intelligent sampling
   - Always exports spans with errors (100% coverage for debugging)
   - Samples normal operations at configurable rate (default 5%)
   - Uses trace_id modulo for deterministic sampling across distributed traces

3. **Manual Instrumentation API**
   - `trace_operation()`: Context manager for tracing code blocks
   - `add_span_event()`: Add events to current span
   - `set_span_attribute()`: Set attributes on current span
   - `get_tracer()`: Get tracer instance for custom instrumentation

### Key Design Decisions

**Threading Instrumentation**: ThreadingInstrumentor is critical for propagating trace context to background threads. Without it, spans created in threads will not be linked to parent traces.

**Error-First Sampling**: The ErrorAwareBatchSpanProcessor ensures all errors are captured while reducing costs by sampling successful operations. This is essential for production observability without overwhelming the collector.

**Global State**: Uses `telemetry_initialized` flag to prevent duplicate setup. The `setup_telemetry()` function is idempotent and will skip if already initialized.

## Working with Telemetry

### Adding Traces to New Code

Use the `trace_operation()` context manager:
```python
from core.telemetry import trace_operation

with trace_operation("my_operation", {"key": "value"}):
    # Your code here
    pass
```

### Disabling Telemetry

Set `xray_enabled=False` when calling `setup_telemetry()` or pass it to `trace_operation()`.

### Span Attributes

Only primitive types (str, int, float, bool) are directly supported. Other types are automatically converted to strings.

### Configuring Instrumentors

The `setup_telemetry()` function accepts an `instrumentors` parameter to specify which libraries are automatically instrumented. This follows the Open/Closed Principle - you can extend functionality without modifying the library code.

#### Default Behavior (Manual Instrumentation Only)

By default, if you don't specify instrumentors, **only manual instrumentation is enabled**:
- `trace_operation()` - Manual tracing of code blocks
- `add_span_event()` - Manual span events
- `set_span_attribute()` - Manual span attributes

```python
from core.telemetry import setup_telemetry

setup_telemetry(
    environment=ENVIRONMENT,
    service_name=OTEL_SERVICE_NAME,
    xray_enabled=XRAY_ENABLED,
    otlp_endpoint=OTLP_ENDPOINT,
    sampling_rate=SAMPLING_RATE,
)
# No automatic instrumentation - explicit is better than implicit
```

#### Flask Applications

For Flask applications, you need to include FlaskInstrumentor to trace incoming HTTP requests:

```python
from core.telemetry import setup_telemetry
from opentelemetry.instrumentation.flask import FlaskInstrumentor
from opentelemetry.instrumentation.threading import ThreadingInstrumentor
from opentelemetry.instrumentation.requests import RequestsInstrumentor

setup_telemetry(
    environment=ENVIRONMENT,
    service_name=OTEL_SERVICE_NAME,
    xray_enabled=XRAY_ENABLED,
    otlp_endpoint=OTLP_ENDPOINT,
    sampling_rate=SAMPLING_RATE,
    instrumentors=[
        ThreadingInstrumentor,
        FlaskInstrumentor,
        RequestsInstrumentor,
    ],
)
```

**Note**: Requires `opentelemetry-instrumentation-flask` package:
```bash
poetry add opentelemetry-instrumentation-flask
```

#### Custom Configurations

You can specify any combination of instrumentors:

```python
from opentelemetry.instrumentation.threading import ThreadingInstrumentor
from opentelemetry.instrumentation.requests import RequestsInstrumentor

# Minimal setup - threading only
setup_telemetry(..., instrumentors=[ThreadingInstrumentor])

# No auto-instrumentation (manual only)
setup_telemetry(..., instrumentors=[])
```

#### Available Instrumentors

Common instrumentors include:
- `ThreadingInstrumentor` - Thread context propagation (always recommended)
- `FlaskInstrumentor` - Flask web framework
- `RequestsInstrumentor` - requests HTTP client
- `HTTPXClientInstrumentor` - httpx HTTP client
- `PsycopgInstrumentor` - PostgreSQL via psycopg
- And many more from the OpenTelemetry ecosystem
