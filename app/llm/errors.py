"""LLM-layer error hierarchy.

These are the only exceptions that escape ``app/llm/``.
Callers (the extraction orchestrator) catch these; they never see the
underlying provider SDK or HTTP exceptions directly.
"""


class LLMError(Exception):
    """Base class for all LLM errors.  Never raised directly."""


class LLMTimeoutError(LLMError):
    """The provider did not respond within ``LLM_TIMEOUT_S`` seconds."""


class LLMTransportError(LLMError):
    """A network-level error occurred (connection refused, DNS failure, etc.).
    Raised after all transport retries are exhausted."""


class LLMValidationError(LLMError):
    """The LLM returned a response that could not be parsed as valid JSON
    or did not conform to the output schema, even after one retry."""
