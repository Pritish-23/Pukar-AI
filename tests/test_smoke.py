"""Smoke tests: the package installs, imports, and reports its version."""

import importlib

import pukar


def test_package_imports_and_has_version() -> None:
    assert pukar.__version__ == "0.0.0"


def test_subpackages_importable() -> None:
    for name in ("pukar.schema", "pukar.rules"):
        assert importlib.import_module(name) is not None
