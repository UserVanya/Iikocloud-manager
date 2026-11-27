"""Compare manager calls with a single SDK demo workflow in memory."""

from __future__ import annotations

import json
from collections.abc import Callable
from importlib import import_module
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Protocol, cast

import pytest


class _ObserverConfig(Protocol):
    _iiko_demo_workflow_observer: Callable[[Path], DemoWorkflowReplay]


# Each accessor, generated method and request keyword must match the original SDK call.
_BINDINGS = {
    "get_organizations": ("organizations", "get_organizations_request"),
    "check_terminal_groups_availability": (
        "terminal_groups",
        "terminal_groups_is_alive_request",
    ),
    "get_external_menu_by_id": ("menu", "menu_request"),
    "get_delivery_order_types": ("dictionaries", "order_types_request"),
    "create_delivery_order": ("deliveries_create_and_update", "create_order_request"),
    "search_deliveries": (
        "deliveries_retrieve",
        "orders_by_delivery_date_and_filter_request",
    ),
    "cancel_delivery_order": ("deliveries_create_and_update", "cancel_order_request"),
    "get_command_status": ("operations", "get_command_status_request"),
    "get_deliveries_by_id": ("deliveries_retrieve", "orders_by_id_request"),
    "get_stop_lists": ("menu", "stop_lists_request"),
    "check_products_in_stop_list": ("menu", "check_stop_list_request"),
    "add_products_to_stop_list": ("menu", "add_products_to_stop_list_request"),
    "remove_products_from_stop_list": ("menu", "remove_products_from_stop_list_request"),
}


class DemoWorkflowReplay:
    def __init__(self, directory: Path, manager: type[Any]) -> None:
        self.path = directory / "manager-workflow.json"
        self.results = json.loads(self.path.read_text()) if self.path.exists() else {}
        self.manager = manager

    async def __call__(self, operation: str, request: Any, response: Any) -> None:
        api, keyword = _BINDINGS[operation]
        calls = 0

        async def received(candidate: Any) -> Any:
            nonlocal calls
            if (
                type(candidate) is not type(request)
                or candidate.to_dict() != request.to_dict()
            ):
                raise ValueError("Manager request differs from the SDK request")
            calls += 1
            return response

        async def bound_sdk_call(**kwargs: Any) -> Any:
            if set(kwargs) != {keyword}:
                raise ValueError("Manager selected a different SDK request")
            return await received(kwargs[keyword])

        async def accessor() -> SimpleNamespace:
            return SimpleNamespace(**{operation: bound_sdk_call})

        async def execute(method: Any, call: Any) -> Any:
            if method.value != operation:
                raise ValueError("Manager selected a different operation")
            return await call()

        receiver = SimpleNamespace(
            execute_with_retry=execute, **{f"get_{api}_api": accessor}
        )
        if operation == "get_deliveries_by_id":
            receiver._validate_orders_by_id = self.manager._validate_orders_by_id
        names = [operation]
        try:
            if (
                await getattr(self.manager, operation)(receiver, request) is not response
                or calls != 1
            ):
                raise ValueError("Unexpected manager result")
            if operation in {
                "get_command_status",
                "get_deliveries_by_id",
                "cancel_delivery_order",
            }:
                setattr(receiver, operation, received)
                if operation == "get_command_status":
                    names.append("wait_command")
                    value = await self.manager.wait_command(
                        receiver, request.correlation_id, request.organization_id, timeout=1
                    )
                    if value is not response:
                        raise ValueError("Different command status")
                elif operation == "get_deliveries_by_id":
                    names.append("get_delivery_by_id")
                    (order_id,) = request.order_ids
                    value = await self.manager.get_delivery_by_id(
                        receiver, request.organization_id, order_id
                    )
                    if (
                        len(response.orders) != 1
                        or value is not response.orders[0]
                        or value.id != order_id
                    ):
                        raise ValueError("Different order")
                else:
                    names.append("cancel_order")
                    value = await self.manager.cancel_order(
                        receiver,
                        request.organization_id,
                        request.order_id,
                        request.cancel_comment,
                    )
                    if value is not response:
                        raise ValueError("Different cancellation result")
                if calls != 2:
                    raise ValueError("Unexpected number of manager reads")
        except Exception:
            self._save(names, "mismatch")
            raise RuntimeError(f"Manager demo replay failed for {operation}") from None
        self._save(names, "confirmed")

    def _save(self, names: list[str], status: str) -> None:
        self.results.update(dict.fromkeys(names, status))
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(self.results, indent=2) + "\n", encoding="utf-8")
        temporary.replace(self.path)


def pytest_configure(config: pytest.Config) -> None:
    module = (
        f"{__package__}.iikocloud_manager_read_replay"
        if __package__
        else "iikocloud_manager_read_replay"
    )
    manager = import_module(module).manager_from_checkout()
    cast(_ObserverConfig, config)._iiko_demo_workflow_observer = lambda directory: (
        DemoWorkflowReplay(directory, manager)
    )
