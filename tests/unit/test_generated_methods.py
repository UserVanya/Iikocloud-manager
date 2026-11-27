from inspect import signature as inspect_signature
from pathlib import Path
from typing import Any, get_args, get_origin, get_type_hints
from unittest.mock import AsyncMock, MagicMock

import iikocloud_client as sdk
import pytest
from iikocloud_client import ApiException

from iikocloud import IikoCloudApiClientManager
from iikocloud.mixins._base import ApiMethod, default_method_limits
from iikocloud.mixins._generated import OPERATIONS

pytestmark = pytest.mark.unit


def test_generated_operation_manifest() -> None:
    routes = {f"{verb} {path}" for verb, path, _, _ in OPERATIONS.values()}
    expected = Path(__file__).parent / "fixtures/added_routes_2026_11_26.txt"
    assert set(expected.read_text().splitlines()) <= routes
    assert len(routes) == len(OPERATIONS)


def type_tree(hint: Any) -> Any:
    return get_origin(hint) or hint, tuple(map(type_tree, get_args(hint)))


@pytest.mark.parametrize("name", sorted(OPERATIONS))
async def test_generated_forwards_typed_request(
    name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    manager = object.__new__(IikoCloudApiClientManager)
    verb, path, api_class, parameter = OPERATIONS[name]
    assert verb and path.startswith("/")
    api = MagicMock()
    result = object()
    method = AsyncMock(return_value=result)
    setattr(api, name, method)
    sdk_method = getattr(getattr(sdk, api_class), name)
    signature = get_type_hints(sdk_method)
    manager_sig = get_type_hints(getattr(manager, name))
    if parameter:
        assert type_tree(signature[parameter]) == type_tree(manager_sig["request"])
    else:
        assert "request" not in manager_sig
    assert type_tree(signature["return"]) == type_tree(manager_sig["return"])

    monkeypatch.setattr(sdk, api_class, lambda client: api)
    manager._api_client = MagicMock()
    limits = default_method_limits()

    async def execute(key, call):
        assert key == ApiMethod(name)
        assert limits.for_method(key).max_requests > 0
        return await call()

    manager.execute_with_retry = execute
    wrapper = getattr(manager, name)
    request = object()
    assert wrapper.__annotations__["return"]
    args = (request,) if parameter else ()
    assert await wrapper(*args) is result
    kwargs = {parameter: request} if parameter else {}
    if "timeout" in inspect_signature(wrapper).parameters:
        method.assert_awaited_once_with(**kwargs, timeout=None)
        assert await wrapper(*args, timeout=19) is result
        method.assert_awaited_with(**kwargs, timeout=19)
    else:
        method.assert_awaited_once_with(**kwargs)
    method.side_effect = ApiException(status=410)
    with pytest.raises(ApiException) as raised:
        await wrapper(*args)
    assert raised.value.status == 410


def test_generated_limit_override_only_changes_selected_method() -> None:
    from iikocloud.config_reader import MethodRateLimitsSettings
    from iikocloud.mixins._base import MethodRateLimits

    selected = ApiMethod.CREATE_EMPLOYEE_SCHEDULE
    other = ApiMethod.UPDATE_EMPLOYEE_SCHEDULE
    settings = MethodRateLimitsSettings.model_validate(
        {
            selected.value: {"max_requests": 2, "time_window_seconds": 60},
        }
    )
    limits = MethodRateLimits.from_settings(settings)
    assert limits.for_method(selected).max_requests == 2
    assert limits.for_method(selected).time_window_seconds == 60
    assert limits.for_method(other) == default_method_limits().for_method(other)


@pytest.mark.parametrize("with_timeout", [False, True])
async def test_generate_and_call_future_bodyless_operation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, with_timeout: bool
) -> None:
    import json
    import runpy
    import subprocess
    import sys

    parameters = ", timeout: int | None = None" if with_timeout else ""
    verb = "POST" if with_timeout else "GET"
    route = "/future/refresh"
    effective = tmp_path / "effective.json"
    effective.write_text(
        json.dumps({"paths": {route: {verb.lower(): {"operationId": "refresh_future"}}}})
    )
    api_dir = tmp_path / "iikocloud_client/api"
    api_dir.mkdir(parents=True)
    (api_dir / "future_api.py").write_text(
        f"class FutureApi:\n"
        f"    async def refresh_future(self{parameters}) -> None: pass\n"
        f"    def _refresh_future_serialize(self):\n"
        f"        return dict(method={verb!r}, resource_path={route!r})\n"
    )
    subprocess.run(
        [
            sys.executable,
            str(Path(__file__).parents[2] / "tools/generate_sdk_methods.py"),
            "--effective",
            str(effective),
            "--sdk-src",
            str(tmp_path),
            "--output-dir",
            str(tmp_path),
        ],
        check=True,
    )
    generated = tmp_path / "iikocloud/mixins"
    keys = runpy.run_path(str(generated / "_generated_limits.py"))["ApiMethod"]
    import iikocloud.mixins._base as base

    monkeypatch.setattr(base, "ApiMethod", keys)
    module = runpy.run_path(str(generated / "_generated.py"))
    manager = module["GeneratedMethodsMixin"]()
    api = AsyncMock()
    api.refresh_future.return_value = None
    manager._api_client = object()
    monkeypatch.setattr(sdk, "FutureApi", lambda client: api, raising=False)

    async def execute(key, call):
        assert key == keys.REFRESH_FUTURE
        return await call()

    manager.execute_with_retry = execute
    assert await manager.refresh_future() is None
    if with_timeout:
        api.refresh_future.assert_awaited_once_with(timeout=None)
        assert await manager.refresh_future(timeout=12) is None
        api.refresh_future.assert_awaited_with(timeout=12)
    else:
        api.refresh_future.assert_awaited_once_with()
