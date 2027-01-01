"""Check the package's import and typing marker in the development installation."""

from pathlib import Path

import alignment_checker


def test_import_includes_typing_marker() -> None:
    """The import resolves to a regular package with an adjacent PEP 561 marker."""
    assert alignment_checker.__file__ is not None
    assert Path(alignment_checker.__file__).with_name("py.typed").is_file()
