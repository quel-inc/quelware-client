import pytest
import quelware_core.pb.quelware.models.v1 as pb_models
import quelware_core.pb.quelware.system_configuration.v1 as pb_conf
from quelware_core.entities.unit import UnitLabel, UnitStatus

from quelware_client.infra.system_configuration_agent_grpc import (
    SystemConfigurationAgentGrpc,
)


class _Answers:
    metadata = None

    async def list_units(self, _req):
        return pb_conf.ListUnitsResponse(
            units=[
                pb_models.Unit(label="unit-a", status=pb_models.UnitStatus.ACTIVE),
                pb_models.Unit(label="unit-b", status=pb_models.UnitStatus.STANDBY),
            ]
        )


@pytest.mark.asyncio
async def test_each_unit_comes_with_the_status_the_server_holds() -> None:
    agent = SystemConfigurationAgentGrpc.__new__(SystemConfigurationAgentGrpc)
    agent._channel = None
    agent._service = _Answers()

    assert await agent.list_unit_statuses() == {
        UnitLabel("unit-a"): UnitStatus.ACTIVE,
        UnitLabel("unit-b"): UnitStatus.STANDBY,
    }
