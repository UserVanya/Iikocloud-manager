"""Проверить самовывоз на демо, от согласованной записи до чтения отмены."""

import pytest

pytestmark = [pytest.mark.integration, pytest.mark.slow, pytest.mark.danger_write]


class TestDeliveryReadback:
    def test_created_order_is_readable(self, verified_demo_pickup: None) -> None:
        """Фикстура передаёт сообщения SDK реальным публичным методам менеджера."""
