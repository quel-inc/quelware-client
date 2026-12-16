import asyncio
from unittest.mock import AsyncMock

import pytest
from quelware_core.entities.resource import (
    ResourceCategory,
    ResourceId,
    ResourceInfo,
)
from quelware_core.entities.session import SessionToken
from quelware_core.entities.unit import UnitLabel, UnitStatus
from quelware_core.features import known

from quelware_client.core import AgentContainer, QuelwareClient
from quelware_client.core._session import Session
from quelware_client.core.exceptions import UnitUnreachableError
from quelware_client.core.interfaces.worker_agent import UnitVersion
from quelware_client.core.unit_control import UnitConfiguration, UnitControlSpec
from quelware_client.testing.instrument_agent_mock import InstrumentAgentMock
from quelware_client.testing.resource_agent_mock import ResourceAgentMock
from quelware_client.testing.session_agent_mock import SessionAgentMock
from quelware_client.testing.system_configuration_agent_mock import (
    SystemConfigurationAgentMock,
)
from quelware_client.testing.worker_agent_mock import WorkerAgentMock

DENSE = known(["dense_waveform"])


@pytest.mark.asyncio
async def test_agent_initialization():
    agent = AgentContainer()
    agent.system_configuration = SystemConfigurationAgentMock(
        unit_to_status={
            UnitLabel("unit-a"): UnitStatus.ACTIVE,
            UnitLabel("unit-b"): UnitStatus.ACTIVE,
            UnitLabel("unit-c"): UnitStatus.RELEASED,
        }
    )

    def resource_agent_factory(_):
        return ResourceAgentMock([])

    def instrument_agent_factory(_):
        return InstrumentAgentMock()

    client = QuelwareClient(
        agent=agent,
        resource_agent_factory=resource_agent_factory,
        instrument_agent_factory=instrument_agent_factory,
    )
    await client.initialize()

    # access to the properties without error
    client.agent.resource(UnitLabel("unit-a"))
    client.agent.resource(UnitLabel("unit-b"))
    client.agent.instrument(UnitLabel("unit-a"))
    client.agent.instrument(UnitLabel("unit-b"))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "status", [s for s in UnitStatus if s is not UnitStatus.ACTIVE], ids=str
)
async def test_the_client_keeps_only_the_units_the_server_holds_as_active(
    status: UnitStatus,
):
    agent = AgentContainer()
    agent.system_configuration = SystemConfigurationAgentMock(
        unit_to_status={
            UnitLabel("unit-a"): UnitStatus.ACTIVE,
            UnitLabel("unit-b"): status,
        }
    )
    client = QuelwareClient(agent=agent)

    await client.initialize()

    assert client.list_unit_labels() == [UnitLabel("unit-a")]


@pytest.mark.asyncio
async def test_the_client_uses_every_unit_whatever_its_status_when_asked():
    agent = AgentContainer()
    agent.system_configuration = SystemConfigurationAgentMock(
        unit_to_status={
            UnitLabel("unit-a"): UnitStatus.ACTIVE,
            UnitLabel("unit-b"): UnitStatus.STANDBY,
        }
    )
    client = QuelwareClient(agent=agent, active_units_only=False)

    await client.initialize()

    assert client.list_unit_labels() == [UnitLabel("unit-a"), UnitLabel("unit-b")]


@pytest.mark.asyncio
async def test_rediscover_units_follows_the_status_the_server_holds_now():
    unit_to_status = {
        UnitLabel("unit-a"): UnitStatus.ACTIVE,
        UnitLabel("unit-b"): UnitStatus.STANDBY,
    }
    agent = AgentContainer()
    agent.system_configuration = SystemConfigurationAgentMock(unit_to_status)
    resources = {
        ul: ResourceAgentMock(
            [ResourceInfo(id=ResourceId(f"{ul}:p1"), category=ResourceCategory.PORT)]
        )
        for ul in unit_to_status
    }
    client = QuelwareClient(agent=agent, resource_agent_factory=resources.__getitem__)
    await client.initialize()

    unit_to_status[UnitLabel("unit-a")] = UnitStatus.UNAVAILABLE
    unit_to_status[UnitLabel("unit-b")] = UnitStatus.ACTIVE
    units = await client.rediscover_units()

    assert units == [UnitLabel("unit-b")]
    assert client.list_unit_labels() == [UnitLabel("unit-b")]
    assert [r.id for r in await client.list_resource_infos()] == [
        ResourceId("unit-b:p1")
    ]


@pytest.mark.asyncio
async def test_rediscover_units_drops_the_agents_of_a_unit_it_leaves_out():
    unit_to_status = {UnitLabel("unit-a"): UnitStatus.ACTIVE}
    agent = AgentContainer()
    agent.system_configuration = SystemConfigurationAgentMock(unit_to_status)
    client = QuelwareClient(
        agent=agent,
        resource_agent_factory=lambda _: ResourceAgentMock([]),
        instrument_agent_factory=lambda _: InstrumentAgentMock(),
        worker_agent_factory=lambda _: WorkerAgentMock(version=UnitVersion("1.0")),
    )
    await client.initialize()

    unit_to_status[UnitLabel("unit-a")] = UnitStatus.UNAVAILABLE
    await client.rediscover_units()

    with pytest.raises(ValueError):
        agent.resource(UnitLabel("unit-a"))
    with pytest.raises(ValueError):
        agent.instrument(UnitLabel("unit-a"))
    assert agent.unit_version(UnitLabel("unit-a")) is None


@pytest.mark.asyncio
async def test_list_resources():
    agent = AgentContainer()
    agent.system_configuration = SystemConfigurationAgentMock(
        unit_to_status={
            UnitLabel("unit-a"): UnitStatus.ACTIVE,
            UnitLabel("unit-b"): UnitStatus.ACTIVE,
        }
    )
    agent.update_resource_agent(
        UnitLabel("unit-a"),
        ResourceAgentMock(
            resource_infos=[
                ResourceInfo(id=ResourceId("unit-a:p1"), category=ResourceCategory.PORT)
            ]
        ),
    )
    agent.update_resource_agent(
        UnitLabel("unit-b"),
        ResourceAgentMock(
            resource_infos=[
                ResourceInfo(
                    id=ResourceId("unit-b:p1"), category=ResourceCategory.PORT
                ),
                ResourceInfo(
                    id=ResourceId("unit-b:i1"), category=ResourceCategory.INSTRUMENT
                ),
                ResourceInfo(
                    id=ResourceId("unit-b:i2"), category=ResourceCategory.INSTRUMENT
                ),
            ]
        ),
    )
    client = QuelwareClient(agent=agent)
    await client.initialize()
    res = await client.list_resource_infos()

    print(res)
    assert len(res) == 1 + 3


class _ResourceAgentRaising(ResourceAgentMock):
    def __init__(self, exc: Exception):
        super().__init__([])
        self._exc = exc

    async def list_resource_infos(self) -> list[ResourceInfo]:
        raise self._exc


async def _client_with_unit_b_raising(exc: Exception) -> QuelwareClient:
    agent = AgentContainer()
    agent.system_configuration = SystemConfigurationAgentMock(
        unit_to_status={
            UnitLabel("unit-a"): UnitStatus.ACTIVE,
            UnitLabel("unit-b"): UnitStatus.ACTIVE,
        }
    )
    agents = {
        UnitLabel("unit-a"): ResourceAgentMock(
            [ResourceInfo(id=ResourceId("unit-a:p1"), category=ResourceCategory.PORT)]
        ),
        UnitLabel("unit-b"): _ResourceAgentRaising(exc),
    }
    client = QuelwareClient(agent=agent, resource_agent_factory=agents.__getitem__)
    await client.initialize()
    return client


@pytest.mark.asyncio
async def test_list_resources_leaves_out_a_unit_that_cannot_be_reached():
    client = await _client_with_unit_b_raising(UnitUnreachableError("gone"))

    res = await client.list_resource_infos()

    assert [r.id for r in res] == [ResourceId("unit-a:p1")]


@pytest.mark.asyncio
async def test_list_resources_raises_any_other_failure_of_a_unit():
    client = await _client_with_unit_b_raising(RuntimeError("broken"))

    with pytest.raises(RuntimeError):
        await client.list_resource_infos()


@pytest.mark.asyncio
async def test_open_session():
    target_rsrc_ids = [
        ResourceId("unit-c:i1"),
        ResourceId("unit-c:i2"),
        ResourceId("unit-d:i1"),
    ]
    agent = AgentContainer()
    client = QuelwareClient(
        agent=agent,
    )
    ttl_ms = 3000
    session = client.create_session(target_rsrc_ids, ttl_ms)
    assert isinstance(session, Session)


@pytest.mark.asyncio
async def test_a_session_is_created_with_a_retry_window_of_30_s_by_default():
    resource_ids = [ResourceId("unit-c:i1")]
    agent = AgentContainer()
    open_session = AsyncMock(return_value=(SessionToken("t"), resource_ids))
    agent.session = SessionAgentMock()
    agent.session.open_session = open_session  # type: ignore[method-assign]
    client = QuelwareClient(agent=agent, skip_lock_check=True)

    await client.create_session(resource_ids).open()

    assert open_session.call_args.kwargs["retry_window_ms"] == 30_000


@pytest.mark.asyncio
async def test_get_port():
    unit_label = UnitLabel("unit-a")
    port_id = ResourceId(f"{unit_label}:p1")
    agent = AgentContainer()
    agent.update_resource_agent(
        unit_label,
        ResourceAgentMock([ResourceInfo(id=port_id, category=ResourceCategory.PORT)]),
    )
    client = QuelwareClient(
        agent=agent,
    )

    await client.get_port_info(port_id)


@pytest.mark.asyncio
async def test_get_instrument():
    unit_label = UnitLabel("unit-a")
    inst_id = ResourceId(f"{unit_label}:i1")
    agent = AgentContainer()
    agent.update_resource_agent(
        unit_label,
        ResourceAgentMock(
            [ResourceInfo(id=inst_id, category=ResourceCategory.INSTRUMENT)]
        ),
    )
    client = QuelwareClient(
        agent=agent,
    )

    await client.get_instrument_info(inst_id)


@pytest.mark.asyncio
async def test_get_unit_configuration():
    unit_label = UnitLabel("unit-a")
    config = UnitConfiguration(
        supported=(
            UnitControlSpec(key="x.y", allowed_values=("a", "b"), current_value="a"),
        )
    )
    agent = AgentContainer()
    agent.update_worker_agent(unit_label, WorkerAgentMock(unit_configuration=config))
    client = QuelwareClient(agent=agent)

    result = await client.get_unit_configuration(unit_label)

    assert result == config
    assert result.values() == {"x.y": "a"}


@pytest.mark.asyncio
async def test_initialize_reads_each_units_version_and_takes_a_silent_one_as_old():
    agent = AgentContainer()
    agent.system_configuration = SystemConfigurationAgentMock(
        unit_to_status={
            UnitLabel("unit-a"): UnitStatus.ACTIVE,
            UnitLabel("unit-b"): UnitStatus.ACTIVE,
        }
    )
    new = UnitVersion(version="1.0", features=DENSE)
    workers = {
        UnitLabel("unit-a"): WorkerAgentMock(version=new),
        UnitLabel("unit-b"): WorkerAgentMock(version=None),
    }
    client = QuelwareClient(agent=agent, worker_agent_factory=workers.__getitem__)

    await client.initialize()

    assert client.agent.unit_version(UnitLabel("unit-a")) == new
    assert client.agent.unit_version(UnitLabel("unit-b")) is None


@pytest.mark.asyncio
async def test_the_versions_of_many_units_are_read_at_once():
    units = [UnitLabel(f"unit-{i}") for i in range(200)]
    agent = AgentContainer()
    agent.system_configuration = SystemConfigurationAgentMock(
        unit_to_status=dict.fromkeys(units, UnitStatus.ACTIVE)
    )
    asking: set[UnitLabel] = set()
    everyone = asyncio.Event()

    class _AnswersOnceAllAsk(WorkerAgentMock):
        def __init__(self, ul: UnitLabel):
            super().__init__(version=UnitVersion(version="1.0"))
            self._ul = ul

        async def get_version(self) -> UnitVersion | None:
            asking.add(self._ul)
            if len(asking) == len(units):
                everyone.set()
            # read one after another, the first unit would wait here alone
            await asyncio.wait_for(everyone.wait(), timeout=1.0)
            return await super().get_version()

    client = QuelwareClient(agent=agent, worker_agent_factory=_AnswersOnceAllAsk)

    await client.initialize()

    assert all(agent.unit_version(ul) is not None for ul in units)


@pytest.mark.asyncio
async def test_an_instrument_agent_is_built_once_its_units_version_is_read():
    agent = AgentContainer()
    agent.system_configuration = SystemConfigurationAgentMock(
        unit_to_status={UnitLabel("unit-a"): UnitStatus.ACTIVE}
    )
    new = UnitVersion(version="1.0", features=DENSE)
    seen: list[UnitVersion | None] = []

    def instrument_agent_factory(ul: UnitLabel) -> InstrumentAgentMock:
        seen.append(agent.unit_version(ul))
        return InstrumentAgentMock()

    client = QuelwareClient(
        agent=agent,
        instrument_agent_factory=instrument_agent_factory,
        worker_agent_factory=lambda _: WorkerAgentMock(version=new),
    )

    await client.initialize()

    assert seen == [new]
