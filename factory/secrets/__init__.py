"""Log-redaction filter for keeping secret plaintexts out of worker logs."""

from .redaction import install_redaction_filter

__all__ = ["install_redaction_filter"]
