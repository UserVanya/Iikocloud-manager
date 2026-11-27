"""Выбор выделенного write-товара из опубликованного внешнего меню."""

from collections.abc import Iterator
from math import isfinite
from uuid import UUID

from iikocloud_client import (
    ExternalMenuItem,
    ExternalMenuItem2,
    ExternalMenuResponse,
    ExternalMenuV2,
    ExternalMenuV3,
    ExternalMenuV4,
)


def _visible_items(
    menu: ExternalMenuResponse,
) -> Iterator[ExternalMenuItem | ExternalMenuItem2]:
    contents = menu.actual_instance
    if isinstance(contents, ExternalMenuV2):
        for group in contents.item_categories:
            if not group.is_hidden:
                yield from group.items
    elif isinstance(contents, ExternalMenuV3):
        for group_v3 in contents.item_groups:
            if not group_v3.is_hidden:
                yield from group_v3.items
    elif isinstance(contents, ExternalMenuV4):
        for group_v4 in contents.item_groups:
            if not group_v4.is_hidden:
                for entry in group_v4.items:
                    if isinstance(entry.actual_instance, ExternalMenuItem2):
                        yield entry.actual_instance


def select_write_product(
    menu: ExternalMenuResponse, product_id: UUID, organization_id: UUID
) -> tuple[UUID, float]:
    """Вернуть цену выделенного товара в организации для заказа без размера."""
    matched = False
    for item in _visible_items(menu):
        item_id = item.item_id if isinstance(item, ExternalMenuItem) else item.id
        if item.is_hidden or (item_id or "").lower() != str(product_id):
            continue
        matched = True
        for size in item.item_sizes:
            if size.is_hidden or not size.is_default:
                continue
            for price in size.prices or []:
                orgs = [value.lower() for value in price.organizations or []]
                if (
                    price.organization_id != organization_id
                    and str(organization_id) not in orgs
                ):
                    continue
                if price.price is not None and isfinite(price.price) and price.price > 0:
                    return product_id, float(price.price)
    if matched:
        raise ValueError(
            "У выделенного товара нет цены организации для размера по умолчанию"
        )
    raise ValueError("Выделенный товар отсутствует среди видимых товаров меню")
