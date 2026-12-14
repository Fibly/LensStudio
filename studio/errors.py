"""Typed failures, so callers branch on the kind of error instead of its wording."""


class NumericalError(RuntimeError):
    """A calculation produced non-finite or invalid values (not a device failure)."""


class AimingError(ValueError):
    """Rays could not be aimed through the stop for the requested conditions."""


class BlockedError(ValueError):
    """No rays reach the image for the requested field or source."""


class JobError(str):
    """A background failure message that also carries its category:
    'device', 'numerical', 'aiming', 'blocked', 'cancelled' or 'error'."""
    category = 'error'

    @classmethod
    def from_exception(cls, error):
        message = cls(plain_message(error))
        message.details = str(error)
        from .render import DeviceError
        message.category = ('device' if isinstance(error, DeviceError) else
                            'numerical' if isinstance(error, NumericalError) else
                            'aiming' if isinstance(error, AimingError) else
                            'blocked' if isinstance(error, BlockedError) else
                            'cancelled' if isinstance(error, InterruptedError) else 'error')
        message.exception_type = type(error).__name__
        return message


def plain_message(error):
    """A short explanation of a file or format failure; other errors keep their own text."""
    import json
    if isinstance(error, json.JSONDecodeError):
        return 'The file is empty.' if not error.doc.strip() else 'The file is not a Lens Studio project or is damaged.'
    if isinstance(error, PermissionError):
        return 'The file is open in another program or the folder is read-only. Close the other program or choose another location.'
    if isinstance(error, FileNotFoundError):
        return 'The file or folder no longer exists.'
    if isinstance(error, IsADirectoryError):
        return 'Choose a file, not a folder.'
    if isinstance(error, OSError) and error.strerror:
        return error.strerror.rstrip('.') + '.'
    return str(error)
