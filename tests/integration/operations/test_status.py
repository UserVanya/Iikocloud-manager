"""Проверка команды кассы на демостенде в общем сценарии стоп-листа."""

import pytest

pytestmark = [pytest.mark.integration, pytest.mark.slow, pytest.mark.danger_write]


class TestCommandStatus:
    def test_status_and_wait_for_stop_list_command(
        self, verified_demo_stop_list: None
    ) -> None:
        """Касса подтвердила адресное удаление, менеджер прочитал статус команды."""
