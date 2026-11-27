"""Compare public manager methods against an existing SDK reply without contacting iiko."""

from __future__ import annotations

import importlib.util
import json
import sys
from collections.abc import Awaitable, Callable, Mapping
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, Protocol, cast

import httpx
from iikocloud_client import ApiClient, Configuration

if TYPE_CHECKING:
    import pytest
    from iikocloud_client import (
        GetPersonalSessionInfoRequest,
        GetPersonalSessionInfoResponse,
        OrdersByIdRequest,
        OrdersResponse,
    )

    from iikocloud import IikoCloudApiClientManager

OPERATIONS = {
    "get_deliveries_by_id": "get_delivery_by_id",
    "get_personal_session_info": "is_personal_session_open",
}


class _WireRequest(Protocol):
    def to_dict(self) -> object: ...


class _ObserverConfig(Protocol):
    _iiko_production_read_observer: Callable[..., ManagerReadReplay]


def manager_from_checkout() -> type[IikoCloudApiClientManager]:
    package = Path(__file__).resolve().parents[1] / "iikocloud"
    source = package / "__init__.py"
    installed = sys.modules.get("iikocloud")
    if installed is None:
        spec = importlib.util.spec_from_file_location("iikocloud", source)
        if spec is None or spec.loader is None:
            raise RuntimeError("Cannot load the manager checkout")
        installed = importlib.util.module_from_spec(spec)
        sys.modules["iikocloud"] = installed
        try:
            spec.loader.exec_module(installed)
        except BaseException:
            del sys.modules["iikocloud"]
            raise
    location = installed.__file__
    if location is None or Path(location).resolve() != source:
        raise RuntimeError("Manager module comes from another checkout")
    return cast("type[IikoCloudApiClientManager]", installed.IikoCloudApiClientManager)


class ManagerReadReplay:
    def __init__(
        self,
        directory: Path,
        manager: type[IikoCloudApiClientManager],
        *,
        routes: Mapping[str, tuple[str, str]] | None = None,
    ) -> None:
        self.routes = dict(routes) if routes is not None else None
        self.path = directory / (
            "manager-methods.json" if routes is not None else "manager-helpers.json"
        )
        self.manager = manager
        names = routes.keys() if routes is not None else OPERATIONS.values()
        self.results = dict.fromkeys(names, "not_observed")
        self.save()

    def save(self) -> None:
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(self.results, indent=2) + "\n", encoding="utf-8")
        temporary.replace(self.path)

    async def _replay_method(
        self, operation: str, request: object, response: object, route: tuple[str, str]
    ) -> None:
        # Only this in-memory transport is attached to the replay client. Its
        # receiver has neither a token manager nor the live SDK client.
        host = "https://manager-replay.invalid"
        calls = 0
        requests = 0
        try:
            async with ApiClient(Configuration(host=host)) as client:
                expected_body = client.sanitize_for_serialization(request)
                received_body = client.sanitize_for_serialization(response)
                verb, path = route

                def receive(wire: httpx.Request) -> httpx.Response:
                    nonlocal requests
                    requests += 1
                    if (
                        requests != 1
                        or wire.method != verb
                        or wire.url != httpx.URL(host + path)
                        or "authorization" in wire.headers
                        or json.loads(wire.content) != expected_body
                    ):
                        raise ValueError("Manager wire request mismatch")
                    return httpx.Response(200, json=received_body)

                client.rest_client.pool_manager = httpx.AsyncClient(
                    transport=httpx.MockTransport(receive), trust_env=False
                )

                async def execute(
                    key: Any, call: Callable[[], Awaitable[object]]
                ) -> object:
                    nonlocal calls
                    calls += 1
                    if calls != 1 or key.value != operation:
                        raise ValueError("Manager operation mismatch")
                    return await call()

                receiver = SimpleNamespace(_api_client=client, execute_with_retry=execute)
                value = await getattr(self.manager, operation)(receiver, request)
                matches = (
                    calls == requests == 1
                    and type(value) is type(response)
                    and client.sanitize_for_serialization(value) == received_body
                )
        except Exception:
            # Upstream rows and validation errors can include private business data.
            matches = False
        self.results[operation] = "matched" if matches else "mismatch"
        self.save()

    async def __call__(self, operation: str, request: object, response: object) -> None:
        if self.routes is not None:
            if operation in self.routes:
                await self._replay_method(
                    operation, request, response, self.routes[operation]
                )
            return
        name = OPERATIONS.get(operation)
        if name is None:
            return
        called = False

        async def already_received(candidate: _WireRequest) -> object:
            nonlocal called
            if (
                called
                or type(candidate) is not type(request)
                or candidate.to_dict() != request.to_dict()
            ):
                raise ValueError("Manager request differs from the observed SDK request")
            called = True
            return response

        # This receiver only provides one response. It cannot get an API client or a token.
        receiver = cast(
            "IikoCloudApiClientManager", SimpleNamespace(**{operation: already_received})
        )
        status = "response_unconfirmed"
        try:
            if operation == "get_deliveries_by_id":
                order_request = cast("OrdersByIdRequest", request)
                order_response = cast("OrdersResponse", response)
                if order_request.order_ids is None:
                    raise ValueError("Expected an order ID")
                (order_id,) = order_request.order_ids
                item = await self.manager.get_delivery_by_id(
                    receiver, str(order_request.organization_id), str(order_id)
                )
                if (
                    called
                    and len(order_response.orders) == 1
                    and item is order_response.orders[0]
                    and item is not None
                    and item.id == order_id
                    and item.organization_id == order_request.organization_id
                    and item.order is not None
                    and item.creation_status == "Success"
                    and item.error_info is None
                ):
                    status = "confirmed"
            else:
                session_request = cast("GetPersonalSessionInfoRequest", request)
                session_response = cast("GetPersonalSessionInfoResponse", response)
                flag = await self.manager.is_personal_session_open(
                    receiver,
                    str(session_request.employee_id),
                    str(session_request.organization_id),
                    str(session_request.terminal_group_id),
                )
                if called and session_response.error in ("NO_ERROR", "", None):
                    if (
                        type(session_response.is_session_opened) is bool
                        and flag is session_response.is_session_opened
                    ):
                        status = "confirmed"
                    elif session_response.is_session_opened is None and flag is False:
                        status = "missing_state_reported_closed"
        except Exception:
            # Error messages can contain production data. Keep only a public outcome here.
            status = "response_unconfirmed" if called else "manager_call_mismatch"
        self.results[name] = status
        self.save()


def pytest_configure(config: pytest.Config) -> None:
    manager = manager_from_checkout()
    cast(_ObserverConfig, config)._iiko_production_read_observer = (
        lambda directory, **options: ManagerReadReplay(directory, manager, **options)
    )
