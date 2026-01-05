import logging
import random
import time
from flask import Flask, jsonify, request
from werkzeug.exceptions import HTTPException
import requests
from opentelemetry.instrumentation.flask import FlaskInstrumentor
from opentelemetry.instrumentation.threading import ThreadingInstrumentor
from opentelemetry.instrumentation.requests import RequestsInstrumentor

from core.telemetry import (
    setup_telemetry,
    trace_operation,
    add_span_event,
    set_span_attribute,
)

from settings import (
    ENVIRONMENT,
    OTEL_SERVICE_NAME,
    XRAY_ENABLED,
    OTLP_ENDPOINT,
    SAMPLING_RATE,
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = Flask(__name__)

setup_telemetry(
    environment=ENVIRONMENT,
    service_name=OTEL_SERVICE_NAME,
    xray_enabled=XRAY_ENABLED,
    otlp_endpoint=OTLP_ENDPOINT,
    sampling_rate=SAMPLING_RATE,
    instrumentors=[
        ThreadingInstrumentor,
        RequestsInstrumentor,
    ],
)

FlaskInstrumentor().instrument_app(app)


@app.get("/health")
def health():
    """Health check endpoint."""
    return jsonify({"status": "healthy", "service": "telemetry-demo"}), 200


@app.post("/api/process")
def process_data():
    """Process data with manual tracing."""
    data = request.get_json() or {}
    user_id = data.get("user_id", "anonymous")

    with trace_operation(
        "process_data",
        attributes={
            "user_id": user_id,
            "data_size": len(str(data)),
        },
    ):
        add_span_event("validation_started")

        # Simulate validation
        time.sleep(0.1)
        set_span_attribute("validation_passed", True)

        add_span_event("processing_started")

        # Simulate processing
        time.sleep(0.2)
        result = {"processed": True, "user_id": user_id, "items": len(data)}

        add_span_event("processing_completed", {"result_size": len(str(result))})

    return jsonify(result), 200


@app.get("/api/random")
def random_operation():
    """Endpoint that randomly succeeds or fails to demonstrate error sampling."""
    with trace_operation("random_operation"):
        # 30% chance of failure to demonstrate error capture
        if random.random() < 0.3:
            set_span_attribute("operation_type", "failure_simulation")
            raise ValueError("Random failure for telemetry demonstration")

        set_span_attribute("operation_type", "success")
        time.sleep(random.uniform(0.05, 0.3))

        return (
            jsonify({"status": "success", "random_value": random.randint(1, 100)}),
            200,
        )


@app.get("/api/external")
def external_call():
    """Simulate external API call (auto-instrumented by requests library)."""

    with trace_operation("external_api_call"):
        add_span_event("calling_external_api")

        try:
            # This will be auto-instrumented by RequestsInstrumentor
            response = requests.get("https://httpbin.org/delay/1", timeout=5)
            set_span_attribute("external_status_code", response.status_code)

            return (
                jsonify({"status": "success", "external_status": response.status_code}),
                200,
            )
        except requests.RequestException as e:
            set_span_attribute("external_error", str(e))
            return jsonify({"status": "error", "message": str(e)}), 500


@app.get("/api/nested")
def nested_operations():
    """Demonstrate nested trace operations."""
    with trace_operation("parent_operation"):
        set_span_attribute("operation_level", "parent")
        time.sleep(0.1)

        with trace_operation("child_operation_1"):
            set_span_attribute("operation_level", "child")
            time.sleep(0.15)

        with trace_operation("child_operation_2"):
            set_span_attribute("operation_level", "child")
            time.sleep(0.1)

    return jsonify({"status": "completed", "operations": 3}), 200


@app.errorhandler(HTTPException)
def handle_http_exception(e):
    """Handle HTTP exceptions (404, 403, etc.)."""
    return jsonify({"error": e.description}), e.code


@app.errorhandler(Exception)
def handle_exception(e):
    """Global exception handler for non-HTTP exceptions."""
    logger.error(f"Unhandled exception: {e}", exc_info=True)
    return jsonify({"error": str(e)}), 500
