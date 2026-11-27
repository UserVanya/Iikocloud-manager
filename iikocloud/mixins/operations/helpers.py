"""Operations helpers mixin — polling статусов команд."""

import asyncio
from uuid import UUID

from iikocloud_client import (
    ErrorCommandStatus,
    GetCommandStatusRequest,
    GetCommandStatusResponse,
    SuccessCommandStatus,
)

from iikocloud.mixins._base import as_uuid
from iikocloud.mixins.operations.core import OperationsCoreMixin

_TERMINAL = (SuccessCommandStatus, ErrorCommandStatus)
_STATUS_REQUESTS: set[asyncio.Task[GetCommandStatusResponse]] = set()


def _status_request_finished(task: asyncio.Task[GetCommandStatusResponse]) -> None:
    _STATUS_REQUESTS.discard(task)
    # После истечения срока транспорт может ещё завершать отменённый запрос.
    if not task.cancelled():
        task.exception()


class OperationsHelpersMixin(OperationsCoreMixin):
    """Публичный operations mixin с polling-helpers."""

    async def wait_command(
        self,
        correlation_id: str | UUID,
        organization_id: str | UUID,
        *,
        timeout: float = 30.0,
        interval: float = 2.0,
    ) -> SuccessCommandStatus | ErrorCommandStatus:
        """Дождаться терминального статуса команды (Success/Error).

        Raises:
            TimeoutError: статус не стал терминальным за timeout
        """
        if timeout <= 0 or interval <= 0:
            raise ValueError("timeout и interval должны быть положительными")
        request = GetCommandStatusRequest(
            organization_id=as_uuid(organization_id),
            correlation_id=as_uuid(correlation_id),
        )
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        last_state = "unknown"
        while (remaining := deadline - loop.time()) > 0:
            poll = asyncio.create_task(self.get_command_status(request))
            _STATUS_REQUESTS.add(poll)
            poll.add_done_callback(_status_request_finished)
            try:
                done, _ = await asyncio.wait({poll}, timeout=remaining)
            finally:
                if not poll.done():
                    poll.cancel()
            if not done or loop.time() >= deadline:
                break
            status = poll.result()
            if isinstance(status, _TERMINAL):
                return status
            last_state = getattr(status, "state", last_state)
            if loop.time() + interval > deadline:
                break
            await asyncio.sleep(interval)
        raise TimeoutError(
            f"wait_command: за {timeout}s статус команды {request.correlation_id} "
            f"остался {last_state}"
        )
