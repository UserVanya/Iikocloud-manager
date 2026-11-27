"""Unit tests for Operations domain mixins."""

import asyncio
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID

import pytest
from iikocloud_client import (
    ErrorCommandStatus,
    GetCommandStatusRequest,
    InProgressCommandStatus,
    SuccessCommandStatus,
)

from tests.unit.conftest import manager_with_stub_api

pytestmark = pytest.mark.unit

ORG_ID = UUID("12345678-1234-1234-1234-123456789abc")
API_SLOT = "_operations_api"


async def test_get_command_status_delegates() -> None:
    """get_command_status проксирует response."""
    manager, mock_api = await manager_with_stub_api(API_SLOT)
    mock_response = MagicMock(spec=SuccessCommandStatus)
    mock_api.get_command_status = AsyncMock(return_value=mock_response)

    request = GetCommandStatusRequest(
        organization_id=ORG_ID, correlation_id=ORG_ID
    )
    result = await manager.get_command_status(request)

    assert result is mock_response
    mock_api.get_command_status.assert_awaited_once_with(
        get_command_status_request=request
    )


async def test_wait_command_success_immediately() -> None:
    """wait_command: Success с первого опроса."""
    manager, mock_api = await manager_with_stub_api(API_SLOT)
    mock_api.get_command_status = AsyncMock(
        return_value=SuccessCommandStatus(state="Success")
    )

    result = await manager.wait_command(ORG_ID, ORG_ID, interval=0.01)

    assert isinstance(result, SuccessCommandStatus)


async def test_wait_command_in_progress_then_success() -> None:
    """wait_command: InProgress -> Success."""
    manager, mock_api = await manager_with_stub_api(API_SLOT)
    mock_api.get_command_status = AsyncMock(
        side_effect=[
            InProgressCommandStatus(state="InProgress"),
            SuccessCommandStatus(state="Success"),
        ]
    )

    result = await manager.wait_command(ORG_ID, ORG_ID, interval=0.01)

    assert isinstance(result, SuccessCommandStatus)
    assert mock_api.get_command_status.await_count == 2


async def test_wait_command_error_status_returned() -> None:
    """wait_command: Error-статус возвращается вызывающему."""
    manager, mock_api = await manager_with_stub_api(API_SLOT)
    mock_api.get_command_status = AsyncMock(
        return_value=ErrorCommandStatus(state="Error", error_reason="boom")
    )

    result = await manager.wait_command(ORG_ID, ORG_ID, interval=0.01)

    assert isinstance(result, ErrorCommandStatus)
    assert result.error_reason == "boom"


async def test_wait_command_timeout() -> None:
    """wait_command: timeout -> TimeoutError."""
    manager, mock_api = await manager_with_stub_api(API_SLOT)
    mock_api.get_command_status = AsyncMock(
        return_value=InProgressCommandStatus(state="InProgress")
    )

    with pytest.raises(TimeoutError, match=str(ORG_ID)) as caught:
        await manager.wait_command(
            ORG_ID, ORG_ID, timeout=0.05, interval=0.01
        )
    assert "InProgress" in str(caught.value)


@pytest.mark.parametrize("return_after_cancellation", [False, True])
async def test_wait_command_deadline_includes_pending_request(
    return_after_cancellation: bool,
) -> None:
    manager, mock_api = await manager_with_stub_api(API_SLOT)
    cancelled = asyncio.Event()

    async def slow_status(**kwargs: object) -> SuccessCommandStatus:
        try:
            await asyncio.sleep(0.15)
        except asyncio.CancelledError:
            cancelled.set()
            if not return_after_cancellation:
                raise
        return SuccessCommandStatus(state="Success")

    mock_api.get_command_status = AsyncMock(side_effect=slow_status)
    with pytest.raises(TimeoutError, match=str(ORG_ID)):
        await manager.wait_command(ORG_ID, ORG_ID, timeout=0.02, interval=0.01)
    await asyncio.wait_for(cancelled.wait(), timeout=1)
    mock_api.get_command_status.assert_awaited_once()


async def test_wait_command_keeps_underlying_timeout() -> None:
    manager, mock_api = await manager_with_stub_api(API_SLOT)
    original = TimeoutError("transport timeout")
    mock_api.get_command_status = AsyncMock(side_effect=original)
    with pytest.raises(TimeoutError) as caught:
        await manager.wait_command(ORG_ID, ORG_ID, timeout=1.0)
    assert caught.value is original


async def test_wait_command_returns_while_transport_finishes_cancellation() -> None:
    manager, api = await manager_with_stub_api(API_SLOT)
    cleaning_up = asyncio.Event()
    release = asyncio.Event()
    finished = asyncio.Event()

    async def status(**kwargs: object) -> SuccessCommandStatus:
        try:
            await asyncio.Event().wait()
            raise AssertionError("The mock HTTP request unexpectedly completed")
        except asyncio.CancelledError:
            cleaning_up.set()
            await release.wait()
            return SuccessCommandStatus(state="Success")
        finally:
            finished.set()

    api.get_command_status = AsyncMock(side_effect=status)
    waiter = asyncio.create_task(manager.wait_command(ORG_ID, ORG_ID, timeout=0.02))
    try:
        await asyncio.wait_for(cleaning_up.wait(), timeout=1)
        done, _ = await asyncio.wait({waiter}, timeout=0.05)
        assert waiter in done, "Transport cleanup is still blocking the caller"
        with pytest.raises(TimeoutError, match=str(ORG_ID)):
            waiter.result()
    finally:
        release.set()
        await asyncio.gather(waiter, return_exceptions=True)
        await asyncio.wait_for(finished.wait(), timeout=1)
