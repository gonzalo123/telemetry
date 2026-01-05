"""Tests for core telemetry functionality."""

import pytest
from unittest.mock import Mock, MagicMock, patch
from pydantic import ValidationError

from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.trace import SpanContext, TraceFlags, StatusCode
from opentelemetry.trace.status import Status

from src.core.telemetry import ErrorAwareBatchSpanProcessor


class TestErrorAwareBatchSpanProcessor:
    """Test suite for ErrorAwareBatchSpanProcessor."""

    def test_valid_sampling_rate_default(self):
        """Test processor accepts default sampling rate."""
        exporter = Mock()
        processor = ErrorAwareBatchSpanProcessor(exporter)
        assert processor.sampling_rate == 0.05

    def test_valid_sampling_rate_zero(self):
        """Test processor accepts 0.0 sampling rate (no normal spans)."""
        exporter = Mock()
        processor = ErrorAwareBatchSpanProcessor(exporter, sampling_rate=0.0)
        assert processor.sampling_rate == 0.0

    def test_valid_sampling_rate_one(self):
        """Test processor accepts 1.0 sampling rate (all spans)."""
        exporter = Mock()
        processor = ErrorAwareBatchSpanProcessor(exporter, sampling_rate=1.0)
        assert processor.sampling_rate == 1.0

    def test_valid_sampling_rate_custom(self):
        """Test processor accepts custom valid sampling rate."""
        exporter = Mock()
        processor = ErrorAwareBatchSpanProcessor(exporter, sampling_rate=0.25)
        assert processor.sampling_rate == 0.25

    def test_invalid_sampling_rate_too_high(self):
        """Test processor rejects sampling rate > 1.0."""
        exporter = Mock()
        with pytest.raises(ValidationError) as exc_info:
            ErrorAwareBatchSpanProcessor(exporter, sampling_rate=1.5)
        assert "sampling_rate" in str(exc_info.value)

    def test_invalid_sampling_rate_too_low(self):
        """Test processor rejects negative sampling rate."""
        exporter = Mock()
        with pytest.raises(ValidationError) as exc_info:
            ErrorAwareBatchSpanProcessor(exporter, sampling_rate=-0.1)
        assert "sampling_rate" in str(exc_info.value)

    def test_invalid_sampling_rate_percentage_mistake(self):
        """Test processor rejects common mistake of passing percentage (50 instead of 0.5)."""
        exporter = Mock()
        with pytest.raises(ValidationError) as exc_info:
            ErrorAwareBatchSpanProcessor(exporter, sampling_rate=50)
        assert "sampling_rate" in str(exc_info.value)

    def test_error_span_always_exported(self):
        """Test that spans with ERROR status are always exported (100% coverage)."""
        exporter = Mock()
        processor = ErrorAwareBatchSpanProcessor(exporter, sampling_rate=0.0)

        # Create mock span with ERROR status
        span = self._create_mock_span(
            trace_id=12345,
            status_code=StatusCode.ERROR,
        )

        # Mock the parent's on_end to verify it's called
        with patch.object(
            processor.__class__.__bases__[0], "on_end"
        ) as mock_parent_on_end:
            processor.on_end(span)
            mock_parent_on_end.assert_called_once_with(span)

    def test_ok_span_respects_sampling_rate(self):
        """Test that OK spans are sampled according to sampling_rate."""
        exporter = Mock()
        processor = ErrorAwareBatchSpanProcessor(exporter, sampling_rate=0.05)

        # Test with trace_id that should be sampled (trace_id % 100 < 5)
        span_sampled = self._create_mock_span(
            trace_id=3,  # 3 % 100 = 3 < 5 → sampled
            status_code=StatusCode.OK,
        )

        # Test with trace_id that should NOT be sampled (trace_id % 100 >= 5)
        span_not_sampled = self._create_mock_span(
            trace_id=50,  # 50 % 100 = 50 >= 5 → not sampled
            status_code=StatusCode.OK,
        )

        with patch.object(
            processor.__class__.__bases__[0], "on_end"
        ) as mock_parent_on_end:
            # Sampled span should call parent's on_end
            processor.on_end(span_sampled)
            assert mock_parent_on_end.call_count == 1

            # Non-sampled span should NOT call parent's on_end
            mock_parent_on_end.reset_mock()
            processor.on_end(span_not_sampled)
            mock_parent_on_end.assert_not_called()

    def test_deterministic_sampling_with_trace_id(self):
        """Test that sampling is deterministic based on trace_id (same trace_id = same decision)."""
        exporter = Mock()
        processor = ErrorAwareBatchSpanProcessor(exporter, sampling_rate=0.1)

        trace_id = 7  # 7 % 100 = 7 < 10 → should be sampled

        with patch.object(
            processor.__class__.__bases__[0], "on_end"
        ) as mock_parent_on_end:
            # Call multiple times with same trace_id
            for _ in range(5):
                span = self._create_mock_span(trace_id=trace_id, status_code=StatusCode.OK)
                processor.on_end(span)

            # Should be called 5 times (deterministic sampling)
            assert mock_parent_on_end.call_count == 5

    def test_sampling_rate_zero_exports_no_ok_spans(self):
        """Test that sampling_rate=0.0 exports zero OK spans."""
        exporter = Mock()
        processor = ErrorAwareBatchSpanProcessor(exporter, sampling_rate=0.0)

        with patch.object(
            processor.__class__.__bases__[0], "on_end"
        ) as mock_parent_on_end:
            # Try 100 different trace IDs
            for trace_id in range(100):
                span = self._create_mock_span(
                    trace_id=trace_id, status_code=StatusCode.OK
                )
                processor.on_end(span)

            # None should be exported
            mock_parent_on_end.assert_not_called()

    def test_sampling_rate_one_exports_all_ok_spans(self):
        """Test that sampling_rate=1.0 exports all OK spans."""
        exporter = Mock()
        processor = ErrorAwareBatchSpanProcessor(exporter, sampling_rate=1.0)

        with patch.object(
            processor.__class__.__bases__[0], "on_end"
        ) as mock_parent_on_end:
            # Try 100 different trace IDs
            for trace_id in range(100):
                span = self._create_mock_span(
                    trace_id=trace_id, status_code=StatusCode.OK
                )
                processor.on_end(span)

            # All 100 should be exported
            assert mock_parent_on_end.call_count == 100

    def test_unset_status_treated_as_ok(self):
        """Test that UNSET status (default) is treated as non-error and respects sampling."""
        exporter = Mock()
        processor = ErrorAwareBatchSpanProcessor(exporter, sampling_rate=0.0)

        span = self._create_mock_span(
            trace_id=12345,
            status_code=StatusCode.UNSET,  # Default status
        )

        with patch.object(
            processor.__class__.__bases__[0], "on_end"
        ) as mock_parent_on_end:
            processor.on_end(span)
            # Should not be exported (sampling_rate=0.0)
            mock_parent_on_end.assert_not_called()

    def test_sampling_distribution_approximate(self):
        """Test that actual sampling rate approximates configured rate over many samples."""
        exporter = Mock()
        sampling_rate = 0.15  # 15%
        processor = ErrorAwareBatchSpanProcessor(exporter, sampling_rate=sampling_rate)

        exported_count = 0
        total_samples = 1000

        with patch.object(
            processor.__class__.__bases__[0], "on_end"
        ) as mock_parent_on_end:
            mock_parent_on_end.side_effect = lambda span: None

            for trace_id in range(total_samples):
                span = self._create_mock_span(
                    trace_id=trace_id, status_code=StatusCode.OK
                )
                processor.on_end(span)
                if mock_parent_on_end.call_count > exported_count:
                    exported_count += 1

        actual_rate = exported_count / total_samples
        # Allow 2% margin of error
        assert abs(actual_rate - sampling_rate) < 0.02

    def test_mixed_error_and_ok_spans(self):
        """Test that ERROR spans are always exported while OK spans follow sampling."""
        exporter = Mock()
        processor = ErrorAwareBatchSpanProcessor(exporter, sampling_rate=0.0)

        spans = [
            self._create_mock_span(trace_id=1, status_code=StatusCode.ERROR),
            self._create_mock_span(trace_id=2, status_code=StatusCode.OK),
            self._create_mock_span(trace_id=3, status_code=StatusCode.ERROR),
            self._create_mock_span(trace_id=4, status_code=StatusCode.OK),
            self._create_mock_span(trace_id=5, status_code=StatusCode.ERROR),
        ]

        with patch.object(
            processor.__class__.__bases__[0], "on_end"
        ) as mock_parent_on_end:
            for span in spans:
                processor.on_end(span)

            # Only 3 ERROR spans should be exported (sampling_rate=0.0 for OK)
            assert mock_parent_on_end.call_count == 3

    # Helper methods

    def _create_mock_span(self, trace_id: int, status_code: StatusCode) -> ReadableSpan:
        """Create a mock ReadableSpan for testing.

        Args:
            trace_id: Trace ID for deterministic sampling
            status_code: Status code (OK, ERROR, UNSET)

        Returns:
            Mock ReadableSpan object
        """
        span = Mock(spec=ReadableSpan)
        span.name = "test_span"

        # Mock SpanContext
        span_context = Mock(spec=SpanContext)
        span_context.trace_id = trace_id
        span_context.span_id = 1
        span_context.trace_flags = TraceFlags.SAMPLED
        span.get_span_context.return_value = span_context

        # Mock Status
        status = Mock(spec=Status)
        status.status_code = status_code
        span.status = status

        return span
