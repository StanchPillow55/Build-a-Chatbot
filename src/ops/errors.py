"""Operational errors. Messages are safe to show in the UI."""


class OpsError(Exception):
    """Base class for expected operational failures."""


class PermissionDenied(OpsError):
    """Demo role cannot read or mutate this record."""


class ValidationError(OpsError):
    """The change breaks an invariant. Nothing authoritative was written."""


class NotFound(OpsError):
    """The referenced record does not exist."""


class ExtractionError(OpsError):
    """The model output could not be used. No authoritative rows were written."""
