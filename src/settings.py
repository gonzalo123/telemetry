import os
from pathlib import Path

from dotenv import load_dotenv


APP_ID = "telemetry-demo"
BASE_DIR = Path(__file__).resolve().parent
ENVIRONMENT = os.getenv("ENVIRONMENT", "local")

load_dotenv(dotenv_path=BASE_DIR / "env" / ENVIRONMENT / ".env")

DEBUG = os.getenv("DEBUG", "false").lower() == "true"
XRAY_ENABLED = os.getenv("XRAY_ENABLED", "true").lower() == "true"
OTEL_SERVICE_NAME = os.getenv("OTEL_SERVICE_NAME", APP_ID)
OTLP_ENDPOINT = os.getenv("OTLP_ENDPOINT", "http://otlp:4318")

_sampling_rate = float(os.getenv("SAMPLING_RATE", "0.05"))
if not 0.0 <= _sampling_rate <= 1.0:
    raise ValueError(
        f"SAMPLING_RATE must be between 0.0 and 1.0, got {_sampling_rate}"
    )
SAMPLING_RATE = _sampling_rate

...
