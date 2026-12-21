"""Domain error types for the dossier-intake-module.

These exceptions are internal to the ingestion package. They are caught
and translated into failure records (SourceFile or UnsupportedFile) before
any result is returned to the caller. IntakeError and its subclasses never
escape the public API boundary.
"""


class IntakeError(Exception):
    """Base class for all ingestion-domain errors; never escapes public API."""
    ...


class ConversionError(IntakeError):
    """Raised inside docx_converter only when LibreOffice conversion fails."""
    ...


class ConfigurationError(IntakeError):
    """Raised at module initialisation when Config is missing or invalid."""
    ...
