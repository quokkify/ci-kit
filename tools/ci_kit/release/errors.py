from __future__ import annotations


class ReleaseError(Exception):
    exit_code = 1

    def __init__(self, message: str, *, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class NothingToRelease(ReleaseError):
    exit_code = 3


class VersionFileError(ReleaseError):
    """A declared version file whose content or kind on the branch cannot hold a version."""
