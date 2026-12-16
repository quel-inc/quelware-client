from abc import ABC, abstractmethod

from quelware_core.entities.unit import UnitLabel, UnitStatus


class SystemConfigurationAgent(ABC):
    @abstractmethod
    async def list_units(self) -> list[UnitLabel]: ...

    @abstractmethod
    async def list_unit_statuses(self) -> dict[UnitLabel, UnitStatus]:
        """Return each unit of the system with the status the server holds."""


__all__ = ["SystemConfigurationAgent"]
