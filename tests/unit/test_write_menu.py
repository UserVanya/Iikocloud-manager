import json
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from iikocloud_client import ExternalMenuResponse

from tests.integration.conftest import _write_setting
from tests.integration.write_menu import select_write_product

pytestmark = pytest.mark.unit


PRODUCT = UUID(int=1)
ORG = UUID(int=2)


def external_menu(version: int) -> ExternalMenuResponse:
    size = {
        "weight": 1,
        "id": None,
        "itemModifierGroups": [],
        "isDefault": True,
        "prices": [
            {"organizationId": str(UUID(int=3)), "price": 99},
            {"organizations": [str(ORG)], "price": 12},
        ],
    }
    item: dict[str, Any] = {
        "id": str(PRODUCT),
        "type": "DISH",
        "modifierSchemaId": None,
        "orderItemType": "Product",
        "allergenGroupIds": [],
        "splittable": False,
        "itemSizes": [
            dict(size, isDefault=False, prices=[{"organizationId": str(ORG), "price": 90}]),
            dict(size, isHidden=True, prices=[{"organizationId": str(ORG), "price": 85}]),
            size,
        ],
    }
    groups = "itemGroups"
    if version == 2:
        groups = "itemCategories"
        item["itemId"] = item["id"]
        for entry in item["itemSizes"]:
            entry["nutritionPerHundredGrams"] = {}
    body = {
        "id": 1,
        "formatVersion": version,
        "comboCategories": [],
        groups: [{"items": [item]}],
    }
    return ExternalMenuResponse.from_json(json.dumps(body))


@pytest.mark.parametrize("version", [2, 3, 4])
def test_select_only_explicit_product_and_organization_price(version: int) -> None:
    menu = external_menu(version)
    assert select_write_product(menu, PRODUCT, ORG) == (PRODUCT, 12.0)
    with pytest.raises(ValueError, match="отсутствует"):
        select_write_product(menu, UUID(int=4), ORG)
    with pytest.raises(ValueError, match="цены организации"):
        select_write_product(menu, PRODUCT, UUID(int=5))


def test_dedicated_write_settings_use_existing_write_section(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "profile.yml"
    path.write_text(f"write:\n  product_id: {PRODUCT}\n")
    # This file stands in for the checkout's approved private demo configuration.
    monkeypatch.setattr("tests.integration.conftest._REFERENCE_CONFIG", path)
    monkeypatch.setenv("IIKOCLOUD_TEST_CONFIG", str(path))
    monkeypatch.delenv("IIKO_WRITE_PRODUCT_ID", raising=False)
    monkeypatch.delenv("IIKOCLOUD_WRITE_ENV_FILE", raising=False)
    assert _write_setting("IIKO_WRITE_PRODUCT_ID") == str(PRODUCT)
