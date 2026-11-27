"""Helpers shared by every test package.

Integration fixtures live in tests/integration/conftest.py, unit helpers
in tests/unit/conftest.py.
"""

from __future__ import annotations

import random

import pytest


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("iiko demo")
    group.addoption(
        "--allow-live-write",
        action="store_true",
        help="Разрешить запись в демо-сценарии SDK",
    )
    group.addoption(
        "--allow-audit-residue",
        action="store_true",
        help="Разрешить журналирование команды кассой",
    )


def generate_random_phone() -> str:
    """Генерирует случайный номер телефона для тестов."""
    return f"+7{random.randint(1000000000, 1999999999)}"
