import pytest
from grpclib import GRPCError
from grpclib.const import Status

from quelware_client.core.exceptions import UnitUnreachableError
from quelware_client.infra.resource_agent_grpc import ResourceAgentGrpc


class _Raises:
    metadata = None

    def __init__(self, exc: BaseException):
        self._exc = exc

    async def list_resources(self, _req):
        raise self._exc


def _agent_raising(exc: BaseException) -> ResourceAgentGrpc:
    agent = ResourceAgentGrpc.__new__(ResourceAgentGrpc)
    agent._channel = None
    agent._service = _Raises(exc)
    return agent


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "exc",
    [
        TimeoutError("Deadline exceeded"),
        ConnectionRefusedError(),
        GRPCError(Status.UNAVAILABLE, "Upstream unavailable"),
        GRPCError(Status.DEADLINE_EXCEEDED, "too late"),
    ],
)
async def test_a_unit_that_cannot_be_reached_is_reported_as_unreachable(
    exc: BaseException,
) -> None:
    with pytest.raises(UnitUnreachableError):
        await _agent_raising(exc).list_resource_infos()


@pytest.mark.asyncio
async def test_a_refusal_from_a_reached_unit_is_not_taken_as_unreachable() -> None:
    with pytest.raises(GRPCError):
        await _agent_raising(
            GRPCError(Status.UNAUTHENTICATED, "bad token")
        ).list_resource_infos()
