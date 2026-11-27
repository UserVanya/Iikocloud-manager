"""Фикстуры для интеграционных тестов.

Интеграционные тесты работают в ОДНОМ session-scoped event loop
(loop_scope="session") — это соответствует правилу использования
менеджера «один процесс — один event loop» и не пересоздаёт
сессию iikocloud на каждый тест.
"""

from __future__ import annotations

import logging
import os
import sys
from collections.abc import AsyncGenerator
from functools import lru_cache
from pathlib import Path
from uuid import UUID

import pytest
import pytest_asyncio
from dotenv import dotenv_values, load_dotenv
from iikocloud_client import (
    MenuRequest,
    TerminalGroupsIsAliveRequest,
    TerminalGroupsRequest,
)
from yaml import CSafeLoader as SafeLoader
from yaml import load as yaml_load

from iikocloud import IikoCloudApiClientManager, IikoCloudConfig
from tests.integration.stop_list_workflow import run_guarded_demo
from tests.integration.write_menu import select_write_product

logger = logging.getLogger(__name__)

# Роли тестовых серверов — секции верхнего уровня в config.test.yml.
READ = "read"  # стабильный ключ: только read-тесты
WRITE = "write"  # тестовый ключ/стенд: write- и session-тесты

_REFERENCE_CONFIG = Path(__file__).resolve().parents[2] / "config.test.yml"
_integration_used = False


def _mark_integration_used() -> None:
    global _integration_used
    _integration_used = True


@lru_cache
def _read_test_config(role: str) -> IikoCloudConfig | None:
    """Прочитать секцию тестового конфига (config.test.yml) для роли.

    Полностью изолировано от боевого config.yml: тесты НИКОГДА не используют
    get_iikocloud_config()/IIKOCLOUD_CONFIG. Кредешелы тестовых серверов
    живут только в файле, путь к которому указан в IIKOCLOUD_TEST_CONFIG.

    Возвращает None (без исключений), если переменная не задана, файла нет
    или в нём отсутствует нужная секция — вызывающий решает, skip это или no-op.

    Кэшируется по роли: файл читается и парсится один раз на роль за процесс.
    Секции без rate_limits валидируются с дефолтами MethodRateLimitsSettings.
    """
    load_dotenv()
    path = os.getenv("IIKOCLOUD_TEST_CONFIG")
    if not path:
        return None
    section = _test_section(path, role)
    if section is None:
        return None
    expected = _test_section(str(_REFERENCE_CONFIG), role)
    other_role = WRITE if role == READ else READ
    other = _test_section(str(_REFERENCE_CONFIG), other_role)
    identity: tuple[str, ...] = ("api_key", "app_id", "client_secret")
    if role == WRITE:
        identity += ("organization_id", "terminal_group_id", "product_id", "menu_id")
    if (
        expected is None
        or other is None
        or not other.get("api_key")
        or section.get("api_key") == other["api_key"]
        or any(
            not expected.get(key) or section.get(key) != expected[key] for key in identity
        )
    ):
        pytest.fail("Настройки отличаются от назначенного тестового профиля", pytrace=False)
    return IikoCloudConfig.model_validate(section)


@lru_cache
def _test_section(path: str, role: str) -> dict[str, object] | None:
    try:
        with open(path, "rb") as file:
            data = yaml_load(file, Loader=SafeLoader)
    except FileNotFoundError:
        return None
    section = data.get(role) if isinstance(data, dict) else None
    return section if isinstance(section, dict) else None


def load_test_config(role: str) -> IikoCloudConfig:
    """Конфиг тестового сервера для роли или pytest.skip, если его нет."""
    config = _read_test_config(role)
    if config is None:
        pytest.skip(
            f"Нет тестовой конфигурации для роли '{role}'. Задайте "
            f"IIKOCLOUD_TEST_CONFIG и секцию '{role}' в config.test.yml."
        )
    return config


def _section_for(request: pytest.FixtureRequest) -> str:
    """Выбрать сервер по маркеру теста.

    write/test_server/danger_write → write, иначе read.
    """
    node = request.node
    if (
        node.get_closest_marker("write")
        or node.get_closest_marker("test_server")
        or node.get_closest_marker("danger_write")
    ):
        return WRITE
    return READ


@pytest.fixture
def write_config() -> IikoCloudConfig:
    """Конфиг тестового (write) сервера для тестов, создающих менеджер вручную."""
    return load_test_config(WRITE)


def _run_verified_demo(pytestconfig: pytest.Config, workflow: str) -> None:
    if not (
        pytestconfig.getoption("--allow-live-write")
        and pytestconfig.getoption("--allow-audit-residue")
    ):
        pytest.skip("Для записи на демо нужны --allow-live-write и --allow-audit-residue")
    load_test_config(WRITE)
    sdk = Path(__file__).resolve().parents[3] / "Iikocloud-py-sdk"
    run_guarded_demo(sdk, sys.executable, workflow)


@pytest.fixture(scope="session")
def verified_demo_stop_list(pytestconfig: pytest.Config) -> None:
    """Оба теста стоп-листа проверяют одно добавление и одну уборку."""
    _run_verified_demo(pytestconfig, "stop-list")


@pytest.fixture(scope="session")
def verified_demo_pickup(pytestconfig: pytest.Config) -> None:
    """Сверить создание, суммы и отмену одного заказа вызовами SDK и менеджера."""
    _run_verified_demo(pytestconfig, "pickup")


@pytest_asyncio.fixture(loop_scope="session")
async def manager(request: pytest.FixtureRequest) -> IikoCloudApiClientManager:
    """Менеджер для сервера, выбранного по маркеру теста (multitone — переиспользуется).

    write/test_server-тесты → write-секция, остальные → read. Оба ключа могут
    жить одновременно в одном прогоне: multitone ключует инстансы по credentials.

    Не закрывает соединения после теста: экземпляр живёт в session loop
    и переиспользуется. Закрытие — в session-level teardown (_session_teardown).
    """
    _mark_integration_used()
    config = load_test_config(_section_for(request))
    return await IikoCloudApiClientManager.from_config(config)


@pytest_asyncio.fixture(loop_scope="session")
async def fresh_manager(
    request: pytest.FixtureRequest,
) -> AsyncGenerator[IikoCloudApiClientManager, None]:
    """Свежий менеджер: сбрасывает все экземпляры до и после теста.

    Сервер выбирается по маркеру теста (как у manager). Используется для
    тестов токенов/конкурентности, где нужен чистый старт.
    """
    _mark_integration_used()
    await IikoCloudApiClientManager.close_all()

    config = load_test_config(_section_for(request))
    mgr = await IikoCloudApiClientManager.from_config(config)
    yield mgr

    await IikoCloudApiClientManager.close_all()


@pytest_asyncio.fixture(loop_scope="session")
async def organization_id(
    manager: IikoCloudApiClientManager, request: pytest.FixtureRequest
) -> UUID:
    """Выделенная организация для write-сценария, первая доступная для чтения."""
    if _section_for(request) == WRITE:
        return UUID(_write_setting("IIKO_WRITE_ORGANIZATION_ID"))
    resp = await manager.get_organizations()
    if not resp.organizations:
        pytest.skip("Нет доступных организаций")
    return resp.organizations[0].id


@pytest_asyncio.fixture(scope="session", autouse=True, loop_scope="session")
async def _session_teardown() -> AsyncGenerator[None, None]:
    """Финальная очистка: закрыть все HTTP-сессии менеджера один раз за session."""
    yield

    if not _integration_used:
        return

    try:
        await IikoCloudApiClientManager.close_all()
    except Exception as exc:  # noqa: BLE001
        logger.warning("Session teardown close_all не удался: %s", exc)


@pytest_asyncio.fixture(loop_scope="session")
async def live_terminal_group_id(
    manager: IikoCloudApiClientManager,
    organization_id: UUID,
    request: pytest.FixtureRequest,
) -> UUID:
    """Доступная касса выбранной организации, для демо — закреплённая в конфиге."""
    response = await manager.get_terminal_groups(
        TerminalGroupsRequest(organization_ids=[organization_id])
    )
    groups = [
        g
        for org in response.terminal_groups
        if org.organization_id == organization_id
        for g in org.items
    ]
    if not groups:
        pytest.skip("Нет терминальных групп у выбранной организации")
    group_id = (
        UUID(_write_setting("IIKO_WRITE_TERMINAL_GROUP_ID"))
        if _section_for(request) == WRITE
        else groups[0].id
    )
    if not any(group.id == group_id for group in groups):
        pytest.skip("Выбранная кассовая группа недоступна write-организации")

    alive = await manager.check_terminal_groups_availability(
        TerminalGroupsIsAliveRequest(
            organization_ids=[organization_id],
            terminal_group_ids=[group_id],
        )
    )
    if not any(
        s.organization_id == organization_id
        and s.terminal_group_id == group_id
        and s.is_alive
        for s in alive.is_alive_status
    ):
        pytest.skip("Выбранная кассовая группа не подтвердила доступность")
    return group_id


def _write_setting(name: str) -> str:
    """Профиль write из окружения или явно выбранного файла SDK."""
    load_dotenv()
    value = os.getenv(name)
    env_file = os.getenv("IIKOCLOUD_WRITE_ENV_FILE")
    if not value and env_file:
        value = dotenv_values(env_file, interpolate=False).get(name)
    key = {
        "IIKO_WRITE_PRODUCT_ID": "product_id",
        "IIKO_WRITE_ORGANIZATION_ID": "organization_id",
        "IIKO_WRITE_TERMINAL_GROUP_ID": "terminal_group_id",
        "IIKO_WRITE_EXTERNAL_MENU_ID": "menu_id",
    }[name]
    configured = (_test_section(str(_REFERENCE_CONFIG), WRITE) or {}).get(key)
    if not isinstance(configured, str) or not configured:
        pytest.skip(f"Для write-сценария требуется {name}")
    if value and value != configured:
        pytest.fail("Идентификатор отличается от назначенного демопрофиля", pytrace=False)
    return configured


@pytest_asyncio.fixture(scope="session", loop_scope="session")
async def product() -> tuple[UUID, float]:
    """Выделенный товар write-стенда и его цена по меню организации."""
    product_id = UUID(_write_setting("IIKO_WRITE_PRODUCT_ID"))
    organization = UUID(_write_setting("IIKO_WRITE_ORGANIZATION_ID"))
    menu_id = _write_setting("IIKO_WRITE_EXTERNAL_MENU_ID")
    _mark_integration_used()
    manager = await IikoCloudApiClientManager.from_config(load_test_config(WRITE))
    menus = (await manager.get_external_menus()).external_menus or []
    if not any(str(menu.id) == menu_id for menu in menus):
        pytest.skip("Выбранное опубликованное меню недоступно write-ключу")
    menu = await manager.get_external_menu_by_id(
        MenuRequest(external_menu_id=menu_id, organization_ids=[organization])
    )
    try:
        return select_write_product(menu, product_id, organization)
    except ValueError as exc:
        pytest.skip(str(exc))
