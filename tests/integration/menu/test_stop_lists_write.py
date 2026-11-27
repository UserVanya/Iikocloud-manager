"""Полный цикл стоп-листа на выделенном товаре демостенда."""

import pytest

pytestmark = [pytest.mark.integration, pytest.mark.slow, pytest.mark.danger_write]


class TestStopListLifecycle:
    def test_add_check_remove_cycle(self, verified_demo_stop_list: None) -> None:
        """Проверяем запрет продажи товара и состояние группы после удаления записи."""
