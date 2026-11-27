"""Both legacy pytest entry points must use the same guarded demo workflow."""

import inspect
import subprocess
from collections.abc import Callable
from pathlib import Path
from unittest.mock import patch

import pytest

from tests.integration.menu.test_stop_lists_write import TestStopListLifecycle as MenuCase
from tests.integration.operations.test_status import TestCommandStatus as StatusCase

pytestmark = pytest.mark.unit


def test_legacy_stop_list_nodes_share_one_guarded_session_fixture() -> None:
    from tests.integration import conftest as live

    methods: tuple[Callable[..., None], ...] = (
        MenuCase.test_add_check_remove_cycle,
        StatusCase.test_status_and_wait_for_stop_list_command,
    )
    for method in methods:
        assert list(inspect.signature(method).parameters) == [
            "self",
            "verified_demo_stop_list",
        ]
    assert live.verified_demo_stop_list._fixture_function_marker.scope == "session"


def test_manager_requests_demo_guard_full_workflow_and_manager_replay(
    tmp_path: Path,
) -> None:
    from tests.integration.stop_list_workflow import run_guarded_demo

    sdk = tmp_path / "sdk"
    script = sdk / "tools/check_demo_workflows.py"
    script.parent.mkdir(parents=True)
    script.touch()
    with patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0)) as run:
        run_guarded_demo(sdk, "test-python", "stop-list")
    args, kwargs = run.call_args
    assert args[0] == [
        "test-python",
        str(script),
        "--workflow",
        "stop-list",
        "--allow-live-write",
        "--allow-audit-residue",
        "--with-manager",
    ]
    assert kwargs["cwd"] == sdk


def test_pickup_readback_uses_the_complete_reviewed_demo_workflow() -> None:
    from tests.integration import conftest as live
    from tests.integration.deliveries.test_read import TestDeliveryReadback

    method = TestDeliveryReadback.test_created_order_is_readable
    assert list(inspect.signature(method).parameters) == ["self", "verified_demo_pickup"]
    assert live.verified_demo_pickup._fixture_function_marker.scope == "session"
