.PHONY: help test test-verbose test-cov test-cov-html clean install lint format check

# Default target
help:
	@echo "Available targets:"
	@echo "  make test          - Run tests with pytest"
	@echo "  make test-verbose  - Run tests with verbose output"
	@echo "  make test-cov      - Run tests with coverage report"
	@echo "  make test-cov-html - Run tests with HTML coverage report"
	@echo "  make clean         - Remove cache and build artifacts"
	@echo "  make install       - Install dependencies with Poetry"
	@echo "  make lint          - Run linter (ruff)"
	@echo "  make format        - Format code (ruff)"
	@echo "  make check         - Run tests + linting"

# Run tests
test:
	@echo "Running tests..."
	poetry run pytest tests/ -v

# Run tests with verbose output
test-verbose:
	@echo "Running tests (verbose)..."
	poetry run pytest tests/ -vv -s

# Run tests with coverage
test-cov:
	@echo "Running tests with coverage..."
	poetry run pytest tests/ --cov=src --cov-report=term-missing

# Run tests with HTML coverage report
test-cov-html:
	@echo "Running tests with HTML coverage report..."
	poetry run pytest tests/ --cov=src --cov-report=html
	@echo "Coverage report generated at: htmlcov/index.html"

# Clean cache and artifacts
clean:
	@echo "Cleaning cache and build artifacts..."
	rm -rf .pytest_cache
	rm -rf htmlcov
	rm -rf .coverage
	rm -rf __pycache__
	find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
	find . -type f -name "*.pyc" -delete
	@echo "Clean complete"

# Install dependencies
install:
	@echo "Installing dependencies..."
	poetry install

# Lint code
lint:
	@echo "Running linter..."
	@command -v ruff >/dev/null 2>&1 && poetry run ruff check src/ tests/ || echo "ruff not installed, skipping linting"

# Format code
format:
	@echo "Formatting code..."
	@command -v ruff >/dev/null 2>&1 && poetry run ruff format src/ tests/ || echo "ruff not installed, skipping formatting"

# Run all checks (tests + linting)
check: test lint
	@echo "All checks passed!"
