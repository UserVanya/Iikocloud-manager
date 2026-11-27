from __future__ import annotations

import json
from importlib import import_module
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import pytest
from iikocloud_client import (
    CancelOrderRequest,
    CorrelationIdResponse,
    GetCommandStatusRequest,
    OrdersByIdRequest,
    SuccessCommandStatus,
)

from iikocloud import IikoCloudApiClientManager

demo_replay = import_module("tools.iikocloud_manager_demo_replay")

pytestmark = [pytest.mark.unit, pytest.mark.asyncio]


async def test_all_workflow_bindings_use_the_manager_and_one_existing_response(
    tmp_path: Path,
) -> None:
    org, order, correlation = [UUID(int=i) for i in (1, 2, 3)]
    helper_data = {
        "cancel_delivery_order": (
            CancelOrderRequest(order_id=order, organization_id=org, cancel_comment="probe"),
            CorrelationIdResponse(correlation_id=correlation),
        ),
        "get_command_status": (
            GetCommandStatusRequest(correlation_id=correlation, organization_id=org),
            SuccessCommandStatus(state="Success"),
        ),
        "get_deliveries_by_id": (
            OrdersByIdRequest(order_ids=[order], organization_id=org),
            SimpleNamespace(orders=[SimpleNamespace(id=order)]),
        ),
    }
    observer = demo_replay.DemoWorkflowReplay(tmp_path, IikoCloudApiClientManager)
    for name in demo_replay._BINDINGS:
        request, response = helper_data.get(
            name, (SimpleNamespace(to_dict=lambda: {"probe": 1}), object())
        )
        await observer(name, request, response)
    report = json.loads(observer.path.read_bytes())
    assert set(report) == set(demo_replay._BINDINGS) | {
        "cancel_order",
        "get_delivery_by_id",
        "wait_command",
    }
    assert set(report.values()) == {"confirmed"}
    assert str(org) not in observer.path.read_text()
    restored = demo_replay.DemoWorkflowReplay(tmp_path, IikoCloudApiClientManager)
    assert restored.results == report


async def test_a_manager_call_which_bypasses_the_generated_request_is_rejected(
    tmp_path: Path,
) -> None:
    class IncorrectManager:
        async def get_stop_lists(self, request: object) -> object:
            return object()

    observer = demo_replay.DemoWorkflowReplay(tmp_path, IncorrectManager)
    with pytest.raises(RuntimeError):
        await observer("get_stop_lists", object(), object())
    assert observer.results == {"get_stop_lists": "mismatch"}
