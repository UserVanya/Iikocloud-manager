from types import SimpleNamespace
from typing import cast

import pytest

from tests.integration import conftest as integration

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    "changed",
    [None, "api_key", "organization_id", "terminal_group_id", "product_id", "menu_id"],
)
def test_custom_manager_configuration_and_guarded_sdk_target_must_agree(
    monkeypatch: pytest.MonkeyPatch, changed: str | None
) -> None:
    selected = "/test/selected.yml"
    preset = dict(
        api_key="demo",
        app_id="app",
        client_secret="secret",
        organization_id="org",
        terminal_group_id="terminal",
        product_id="item",
        menu_id="menu",
    )
    monkeypatch.setenv("IIKOCLOUD_TEST_CONFIG", selected)
    monkeypatch.setattr(
        integration, "_read_test_config", integration._read_test_config.__wrapped__
    )

    def section(path: str, role: str) -> dict[str, str]:
        if role == integration.READ:
            return {"api_key": "production-read"}
        if changed and path == selected:
            return {**preset, changed: "other"}
        return preset

    monkeypatch.setattr(integration, "_test_section", section)
    launches: list[tuple[object, ...]] = []
    monkeypatch.setattr(
        integration, "run_guarded_demo", lambda *args: launches.append(args)
    )
    flags = cast(pytest.Config, SimpleNamespace(getoption=lambda option: True))
    if changed:
        with pytest.raises(pytest.fail.Exception, match="тестового профиля"):
            integration._run_verified_demo(flags, "pickup")
        assert not launches
    else:
        integration._run_verified_demo(flags, "pickup")
        assert len(launches) == 1 and launches[0][-1] == "pickup"
