"""Public PEP 517 and PEP 660 hooks."""

from ._version import __version__
from .backend import (
    build_editable,
    build_wheel,
    prepare_metadata_for_build_editable,
    prepare_metadata_for_build_wheel,
)
from .sdist import build_sdist

__all__ = [
    "__version__",
    "build_editable",
    "build_sdist",
    "build_wheel",
    "get_requires_for_build_editable",
    "get_requires_for_build_sdist",
    "get_requires_for_build_wheel",
    "prepare_metadata_for_build_editable",
    "prepare_metadata_for_build_wheel",
]


def get_requires_for_build_wheel(config_settings=None) -> list[str]:
    """All Python build dependencies are declared statically."""
    return []


def get_requires_for_build_editable(config_settings=None) -> list[str]:
    """Editable builds use the same dependencies as regular wheels."""
    return []


def get_requires_for_build_sdist(config_settings=None) -> list[str]:
    """Source archives need no additional Python packages."""
    return []
