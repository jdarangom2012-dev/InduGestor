"""Permite ``python manage.py test`` ejecutando la suite de pytest (pytest-django).

Las pruebas del proyecto están escritas con pytest; este runner evita mantener dos suites.
"""

from argparse import ArgumentParser
from pathlib import Path
from typing import Any

BACKEND_DIR = Path(__file__).resolve().parent.parent


class PytestTestRunner:
    def __init__(
        self, verbosity: int = 1, failfast: bool = False, keepdb: bool = False, **_: Any
    ) -> None:
        self.verbosity = verbosity
        self.failfast = failfast
        self.keepdb = keepdb

    @classmethod
    def add_arguments(cls, parser: ArgumentParser) -> None:
        parser.add_argument("--keepdb", action="store_true", help="Conserva la BD de pruebas.")

    def run_tests(self, test_labels: list[str], **_: Any) -> int:
        import pytest

        argv = ["-c", str(BACKEND_DIR / "pyproject.toml"), "--rootdir", str(BACKEND_DIR)]
        if self.verbosity == 0:
            argv.append("--quiet")
        elif self.verbosity >= 2:
            argv.append("--verbose")
        if self.failfast:
            argv.append("--exitfirst")
        if self.keepdb:
            argv.append("--reuse-db")
        argv.extend(test_labels or [str(BACKEND_DIR / "tests")])
        return int(pytest.main(argv))
