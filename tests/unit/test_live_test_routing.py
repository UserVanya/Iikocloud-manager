"""Check live-test identities and targets using only synthetic credentials."""

import inspect
from types import SimpleNamespace
from uuid import UUID

import pytest
import yaml

from tests.integration import conftest as live

pytestmark = pytest.mark.unit
ORG, OTHER = UUID(int=1), UUID(int=2)


@pytest.fixture
def demo_files(tmp_path, monkeypatch):
    baseline = {
        "read": {"api_key": "production-key", "app_id": "app", "client_secret": "secret"},
        "write": {
            "api_key": "demo-key",
            "app_id": "demo",
            "client_secret": "fixture",
            "organization_id": str(ORG),
            "terminal_group_id": str(OTHER),
            "menu_id": "10",
            "product_id": str(OTHER),
        },
    }
    path = tmp_path / "config.test.yml"
    path.write_text(yaml.safe_dump(baseline))
    monkeypatch.setattr(live, "_REFERENCE_CONFIG", path)
    monkeypatch.setenv("IIKOCLOUD_TEST_CONFIG", str(path))
    live._read_test_config.cache_clear()
    yield baseline
    live._read_test_config.cache_clear()


@pytest.mark.parametrize(
    ("role", "field"),
    [
        ("write", "api_key"),
        ("write", "organization_id"),
        ("write", "client_secret"),
        ("read", "api_key"),
    ],
)
def test_alternative_file_cannot_replace_the_authorized_credentials_or_write_target(
    demo_files, role, field, tmp_path, monkeypatch
):
    assert (
        live.load_test_config(role).api_key.get_secret_value()
        == demo_files[role]["api_key"]
    )
    demo_files[role][field] = "other-value"
    changed = tmp_path / "alternate.yml"
    changed.write_text(yaml.safe_dump(demo_files))
    monkeypatch.setenv("IIKOCLOUD_TEST_CONFIG", str(changed))
    live._read_test_config.cache_clear()
    with pytest.raises(pytest.fail.Exception, match="профил"):
        live.load_test_config(role)


def test_write_target_cannot_be_changed_in_the_environment(demo_files, monkeypatch):
    monkeypatch.setenv("IIKO_WRITE_ORGANIZATION_ID", str(OTHER))
    with pytest.raises(pytest.fail.Exception, match="профил"):
        live._write_setting("IIKO_WRITE_ORGANIZATION_ID")


async def test_every_write_fixture_uses_the_pinned_org_even_for_multi_org_key(
    demo_files, monkeypatch
):
    monkeypatch.delenv("IIKO_WRITE_ORGANIZATION_ID", raising=False)
    request = SimpleNamespace(
        node=SimpleNamespace(get_closest_marker=lambda name: name == "write")
    )

    async def get_organizations():
        return SimpleNamespace(
            organizations=[SimpleNamespace(id=OTHER), SimpleNamespace(id=ORG)]
        )

    manager = SimpleNamespace(get_organizations=get_organizations)
    assert await inspect.unwrap(live.organization_id)(manager, request) == ORG


def test_direct_pytest_collection_routes_business_reads_and_demo_orders():
    import os
    import subprocess
    import sys
    from pathlib import Path

    # Inspect the final pytest marks of the actual modules, classes and methods.
    program = """
import pytest
from types import SimpleNamespace
from tests.integration.conftest import _section_for

class CheckRoutes:
    def pytest_collection_finish(self, session):
        routes = {
            item.nodeid: _section_for(SimpleNamespace(node=item))
            for item in session.items
        }
        assert any('test_list_documents' in name for name in routes)
        assert any('test_get_loyalty_programs' in name for name in routes)
        order_areas = ('orders', 'deliveries', 'banquets', 'drafts')
        demo_cases = ('test_lifecycle', 'test_write', 'test_reserve.py',
                      'test_add_and_remove_category', 'test_calculate_order_loyalty')
        for name, role in routes.items():
            is_order = any('/' + area + '/' in name for area in order_areas)
            demo = is_order or any(word in name for word in demo_cases)
            assert role == ('write' if demo else 'read'), (name, role)

paths = [
    'invoice_processing', 'employees/test_directory_read.py', 'messages/test_read.py',
    'delivery_restrictions', 'customers/test_categories.py',
    'customers/test_discounts_read.py', 'orders', 'deliveries', 'banquets', 'drafts',
]
raise SystemExit(pytest.main(
    ['--collect-only', '-q', *['tests/integration/' + path for path in paths]],
    plugins=[CheckRoutes()],
))
"""
    result = subprocess.run(
        [sys.executable, "-B", "-c", program],
        cwd=Path(__file__).resolve().parents[2],
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "PYTEST_ADDOPTS": ""},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
