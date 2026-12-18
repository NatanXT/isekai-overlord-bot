"""Core domain exceptions for Isekai Overlord Bot."""


class IsekaiBotError(Exception):
    """Base exception for all application errors."""


class ConfigurationError(IsekaiBotError):
    """Raised when configuration cannot be loaded or saved."""


class WindowError(IsekaiBotError):
    """Base exception for window discovery and tracking errors."""


class WindowNotFoundError(WindowError):
    """Raised when a matching window cannot be found."""


class WindowUnavailableError(WindowError):
    """Raised when a tracked window is closed or no longer valid."""


class WindowMinimizedError(WindowError):
    """Raised when an operation requires a non-minimized window."""


class WindowIdentityMismatchError(WindowError):
    """Raised when an HWND no longer matches the expected window identity."""


class CaptureError(IsekaiBotError):
    """Base exception for visual capture failures."""


class CaptureGeometryError(CaptureError):
    """Raised when capture geometry is invalid or outside virtual screen."""


class CaptureBackendError(CaptureError):
    """Raised when the underlying screen capture backend fails."""


class InvalidStateTransitionError(IsekaiBotError):
    """Raised when an illegal application state transition is attempted."""


class SafetyGuardError(IsekaiBotError):
    """Raised when an operational safety check blocks an action."""


class StorageError(IsekaiBotError):
    """Base exception for managed capture storage and retention."""


class StoragePathUnsafeError(StorageError):
    """Raised when a directory or file path violates storage safety rules."""


class StorageCapacityError(StorageError):
    """Raised when storage limits or free disk space prevent saving."""


class ReviewExportError(IsekaiBotError):
    """Raised when generating or validating a review audit package fails."""
