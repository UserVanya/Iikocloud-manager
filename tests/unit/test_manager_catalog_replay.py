"""The manager must make the exact SDK request to its in-memory transport."""

from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from uuid import UUID

import httpx
import iikocloud_client as models
import pytest

from iikocloud import IikoCloudApiClientManager

pytestmark = pytest.mark.unit

# SDK schema paths used by the recorder. Each reply is synthetic and private.
CASES = [
    (
        "calculate_inventory_stock_operations",
        "/api/inventory/v1/stock-operations/calculate",
        models.StockOperationsCalculateRequest,
        models.StockOperationsCalculateResponse,
    ),
    (
        "list_employee_schedules",
        "/api/employees/v1/schedule/list",
        models.ScheduleListRequest,
        models.ScheduleListResponse,
    ),
    (
        "list_employee_schedule_types",
        "/api/employees/v1/schedule/schedule_types/list",
        models.EmployeeScheduleTypeListRequest,
        models.EmployeeScheduleTypeListResponse,
    ),
    (
        "list_inventory_independent_price_lists",
        "/api/inventory/v1/independent-price-list/list",
        models.IndependentPriceListListRequest,
        models.IndependentPriceListListResponse,
    ),
    (
        "list_inventory_storages_v2",
        "/api/inventory/v2/storages/list",
        models.StoragesListRequest,
        models.StorageListResponse,
    ),
    (
        "list_nomenclature_alcohol_classes",
        "/api/nomenclature/v1/alcohol-class/list",
        models.AlcoholClassListRequest,
        models.AlcoholClassListResponse,
    ),
    (
        "list_nomenclature_nutrition_components",
        "/api/nomenclature/v1/nutrition-component/list",
        models.NutritionComponentListRequest,
        models.NutritionComponentListResponse,
    ),
    (
        "list_nomenclature_pay_in_out_types",
        "/api/nomenclature/v1/pay-in-out-type/list",
        models.PayInOutTypeListRequest,
        models.PayInOutTypeListResponse,
    ),
    (
        "list_nomenclature_schedule_types",
        "/api/nomenclature/v1/schedule-type/list",
        models.ScheduleTypeListRequest,
        models.ScheduleTypeListResponse,
    ),
    (
        "list_purchasing_workflows",
        "/api/purchasing/v1/workflows/list",
        models.WorkflowListRequest,
        models.WorkflowListResponse,
    ),
]


@pytest.fixture
def recorder(monkeypatch):
    async def external_http_is_forbidden(*args, **kwargs):
        pytest.fail("The replay attempted to access the network")

    monkeypatch.setattr(
        httpx.AsyncHTTPTransport, "handle_async_request", external_http_is_forbidden
    )
    path = Path(__file__).resolve().parents[2] / "tools/iikocloud_manager_read_replay.py"
    spec = spec_from_file_location("iikocloud_manager_read_replay", path)
    assert spec and spec.loader
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.ManagerReadReplay


@pytest.mark.parametrize(("operation", "route", "request_class", "reply_class"), CASES)
async def test_public_read_serializes_exact_request_and_decodes_same_private_reply(
    recorder, tmp_path, operation, route, request_class, reply_class
):
    org = str(UUID(int=73))
    args: dict[str, object] = {"limit": 1, "offset": 0}
    if operation in {"calculate_inventory_stock_operations", "list_employee_schedules"}:
        day = (
            "2026-11-25"
            if operation == "list_employee_schedules"
            else "2026-11-25T09:00:00Z"
        )
        args.update(dateFrom=day, dateTo=day, organizationIds=[org])
    request = request_class.from_dict(args)
    # The real SDK preserves additional response fields alongside known fields.
    field = {
        "list_inventory_storages_v2": "stores",
        "list_purchasing_workflows": "workflows",
    }.get(operation, "items")
    reply = reply_class.from_dict({field: [], "privateExample": org})
    replay = recorder(
        tmp_path, IikoCloudApiClientManager, routes={operation: ("POST", route)}
    )
    assert replay.results == {operation: "not_observed"}
    await replay(operation, request, reply)
    assert replay.results == {operation: "matched"}
    assert (
        org not in replay.path.read_text()
        and "privateExample" not in replay.path.read_text()
    )


@pytest.mark.parametrize(
    "defect", ["different_route", "different_body", "repeated", "different_result"]
)
async def test_public_call_mismatch_is_redacted_and_does_not_get_credit(
    recorder, tmp_path, defect
):
    name, route, _, _ = CASES[-1]
    request = models.WorkflowListRequest(limit=1, offset=0)
    response = models.WorkflowListResponse.from_dict(
        {"workflows": [{"id": 6, "name": "PRIVATE"}]}
    )

    class ChangedManager(IikoCloudApiClientManager):
        async def list_purchasing_workflows(
            self, request: models.WorkflowListRequest
        ) -> models.WorkflowListResponse:
            model = request
            invoke = IikoCloudApiClientManager.list_purchasing_workflows
            if defect == "different_body":
                model = model.model_copy(update={"limit": 20})
            actual = await invoke(self, model)
            if defect == "repeated":
                await invoke(self, model)
            return (
                models.WorkflowListResponse(workflows=[])
                if defect == "different_result"
                else actual
            )

    expected_route = route + "/different" if defect == "different_route" else route
    replay = recorder(tmp_path, ChangedManager, routes={name: ("POST", expected_route)})
    await replay(name, request, response)
    assert replay.results == {name: "mismatch"} and "PRIVATE" not in replay.path.read_text()
