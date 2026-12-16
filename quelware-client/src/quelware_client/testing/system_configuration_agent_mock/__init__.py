from quelware_core.entities.unit import UnitLabel, UnitStatus

from quelware_client.core.interfaces.system_configuration_agent import (
    SystemConfigurationAgent,
)


class SystemConfigurationAgentMock(SystemConfigurationAgent):
    def __init__(self, unit_to_status: dict[UnitLabel, UnitStatus]):
        self._unit_to_status = unit_to_status

    async def list_units(self) -> list[UnitLabel]:
        return list(self._unit_to_status)

    async def list_unit_statuses(self) -> dict[UnitLabel, UnitStatus]:
        return dict(self._unit_to_status)


__all__ = ["SystemConfigurationAgentMock"]
