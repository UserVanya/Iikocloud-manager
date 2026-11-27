"""Optional production-read observer exercises public helpers without any HTTP client."""

import json
import subprocess
import sys
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from uuid import UUID

import pytest
from iikocloud_client import (
    GetPersonalSessionInfoRequest,
    GetPersonalSessionInfoResponse,
    OrderInfo,
    OrdersByIdRequest,
    OrdersResponse,
)

from iikocloud import IikoCloudApiClientManager

pytestmark = pytest.mark.unit


@pytest.fixture
def replay(tmp_path):
    plugin = Path(__file__).resolve().parents[2] / "tools/iikocloud_manager_read_replay.py"
    spec = spec_from_file_location("iikocloud_manager_read_replay", plugin)
    assert spec and spec.loader
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.ManagerReadReplay(tmp_path, IikoCloudApiClientManager)


def test_live_observer_loads_the_sibling_manager_in_a_fresh_process():
    plugin = Path(__file__).resolve().parents[2] / "tools/iikocloud_manager_read_replay.py"
    script = """
import runpy
import sys
from pathlib import Path

plugin = Path(sys.argv[1])
manager = runpy.run_path(str(plugin))["manager_from_checkout"]()
package = sys.modules["iikocloud"]
assert manager is package.IikoCloudApiClientManager
assert Path(package.__file__).resolve() == plugin.parents[1] / "iikocloud/__init__.py"
"""
    subprocess.run([sys.executable, "-I", "-B", "-c", script, str(plugin)], check=True)


async def test_order_matches_only_a_real_order_for_that_organization(replay):
    org, order = UUID(int=1), UUID(int=2)
    request = OrdersByIdRequest(organization_id=org, order_ids=[order])
    timestamp = "2026-01-02 11:00:00.000"
    item = OrderInfo.model_validate(
        {
            "id": order,
            "organizationId": org,
            "creationStatus": "Success",
            "timestamp": 1,
            "order": {
                "completeBefore": timestamp,
                "cookingStartTime": timestamp,
                "guestsInfo": None,
                "items": [],
                "number": 1,
                "orderType": None,
                "phone": "+70000000000",
                "processedPaymentsSum": None,
                "status": "Closed",
                "sum": 0,
                "terminalGroupId": UUID(int=3),
                "whenCreated": timestamp,
            },
        }
    )
    response = OrdersResponse(correlation_id=UUID(int=4), orders=[item])
    await replay("get_deliveries_by_id", request, response)
    assert replay.results["get_delivery_by_id"] == "confirmed"
    item.organization_id = UUID(int=99)
    await replay("get_deliveries_by_id", request, response)
    assert replay.results["get_delivery_by_id"] == "response_unconfirmed"
    assert all(
        str(identifier) not in replay.path.read_text() for identifier in (org, order)
    )


@pytest.mark.parametrize(
    ("opened", "result"),
    [(True, "confirmed"), (False, "confirmed"), (None, "missing_state_reported_closed")],
)
async def test_read_session_echoes_the_server_state_exactly(replay, opened, result):
    identities = [UUID(int=index) for index in (1, 2, 3)]
    request = GetPersonalSessionInfoRequest(
        organization_id=identities[0],
        employee_id=identities[1],
        terminal_group_id=identities[2],
    )
    response = GetPersonalSessionInfoResponse(
        correlation_id=UUID(int=4), error="NO_ERROR", is_session_opened=opened
    )
    await replay("get_personal_session_info", request, response)
    assert json.loads(replay.path.read_bytes()) == {
        "get_delivery_by_id": "not_observed",
        "is_personal_session_open": result,
    }
