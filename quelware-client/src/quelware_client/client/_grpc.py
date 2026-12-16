import logging

from grpclib.client import Channel
from quelware_core.entities.unit import UnitLabel

from quelware_client.core import AgentContainer, AgentFactory, QuelwareClient
from quelware_client.core.interfaces.diagnostics_agent import DiagnosticsAgent
from quelware_client.core.interfaces.health_agent import HealthAgent
from quelware_client.core.interfaces.instrument_agent import InstrumentAgent
from quelware_client.core.interfaces.pat_provider import PatProvider
from quelware_client.core.interfaces.resource_agent import ResourceAgent
from quelware_client.core.interfaces.session_agent import SessionAgent
from quelware_client.core.interfaces.system_configuration_agent import (
    SystemConfigurationAgent,
)
from quelware_client.core.interfaces.worker_agent import WorkerAgent
from quelware_client.infra.diagnostics_agent_grpc import DiagnosticsAgentGrpc
from quelware_client.infra.health_agent_grpc import HealthAgentGrpc
from quelware_client.infra.instrument_agent_grpc import (
    InstrumentAgentGrpc,
    reads_dense_waveforms,
)
from quelware_client.infra.pat_provider_file import pat_provider_from_config
from quelware_client.infra.resource_agent_grpc import (
    ResourceAgentGrpc,
)
from quelware_client.infra.session_agent_grpc import SessionAgentGrpc
from quelware_client.infra.system_configuration_agent_grpc import (
    SystemConfigurationAgentGrpc,
)
from quelware_client.infra.trigger_agent_grpc import TriggerAgentGrpc
from quelware_client.infra.worker_agent_grpc import WorkerAgentGrpc

logger = logging.getLogger(__name__)


def _create_default_health_agent_factory(channel, pat: str):
    def _default_health_agent_factory(ul: UnitLabel):
        return HealthAgentGrpc(
            channel, metadata={"x-unit-label": str(ul), "x-pat": pat}
        )

    return _default_health_agent_factory


def _create_default_resource_agent_factory(channel, pat: str):
    def _default_resource_agent_factory(ul: UnitLabel):
        return ResourceAgentGrpc(
            channel, metadata={"x-unit-label": str(ul), "x-pat": pat}
        )

    return _default_resource_agent_factory


def _create_default_instrument_agent_factory(channel, pat: str, agents: AgentContainer):
    def _default_command_agent_factory(ul: UnitLabel):
        return InstrumentAgentGrpc(
            channel,
            metadata={"x-unit-label": str(ul), "x-pat": pat},
            use_dense_waveforms=reads_dense_waveforms(agents.unit_version(ul)),
        )

    return _default_command_agent_factory


def _create_default_diagnostics_agent_factory(channel, pat: str):
    def _default_diagnostics_agent_factory(ul: UnitLabel):
        return DiagnosticsAgentGrpc(
            channel, metadata={"x-unit-label": str(ul), "x-pat": pat}
        )

    return _default_diagnostics_agent_factory


def _create_default_worker_agent_factory(channel):
    def _default_worker_agent_factory(ul: UnitLabel):
        return WorkerAgentGrpc(channel, metadata={"x-unit-label": str(ul)})

    return _default_worker_agent_factory


_CENTRAL_SERVER_METADATA_BASE = {"x-unit-label": "central-server"}


def create_quelware_client(  # noqa: PLR0913
    endpoint: str = "localhost",
    port: int = 50051,
    session_agent: SessionAgent | None = None,
    configuration_agent: SystemConfigurationAgent | None = None,
    health_agent_factory: AgentFactory[HealthAgent] | None = None,
    resource_agent_factory: AgentFactory[ResourceAgent] | None = None,
    instrument_agent_factory: AgentFactory[InstrumentAgent] | None = None,
    diagnostics_agent_factory: AgentFactory[DiagnosticsAgent] | None = None,
    worker_agent_factory: AgentFactory[WorkerAgent] | None = None,
    pat: PatProvider | str | None = None,
    active_units_only: bool = True,
) -> QuelwareClient:
    """Create a client connected to a QuEL system over gRPC.

    Opens a gRPC channel to ``endpoint:port`` and builds the default per-unit
    agents. The returned client should be used as an async context manager so
    the channel is closed on exit.

    Args:
        endpoint: Host of the control server.
        port: Port of the control server.
        session_agent: Override for the session agent. Defaults to a gRPC
            agent targeting the central server.
        configuration_agent: Override for the system-configuration agent.
            Defaults to a gRPC agent targeting the central server.
        health_agent_factory: Override for the per-unit health agent factory.
            When omitted, health checks run against a default agent.
        resource_agent_factory: Override for the per-unit resource agent
            factory.
        instrument_agent_factory: Override for the per-unit instrument agent
            factory.
        diagnostics_agent_factory: Override for the per-unit diagnostics agent
            factory.
        worker_agent_factory: Override for the per-unit worker agent factory.
        pat: Personal Access Token used to authenticate. May be the token
            string, a callable returning it, or None to load it from the
            configuration file (``~/.config/quelware-client/pat``).
        active_units_only: When True, the client uses only the units the
            server holds as ACTIVE; when False, every unit of the system,
            whatever its status.

    Returns:
        A configured, not-yet-started `QuelwareClient`.

    Raises:
        ValueError: If ``pat`` is neither a string, a callable, nor None.
    """
    channel = Channel(endpoint, port)

    if pat is None:
        _pat = pat_provider_from_config()
    elif isinstance(pat, str):
        _pat = pat
    elif callable(pat):
        _pat = pat()
    else:
        raise ValueError(f"Unknown type for pat: {pat}")

    agent_container = AgentContainer()

    if health_agent_factory is None:
        health_agent_factory = _create_default_health_agent_factory(channel, _pat)

    if resource_agent_factory is None:
        resource_agent_factory = _create_default_resource_agent_factory(channel, _pat)

    if instrument_agent_factory is None:
        instrument_agent_factory = _create_default_instrument_agent_factory(
            channel, _pat, agent_container
        )

    if diagnostics_agent_factory is None:
        diagnostics_agent_factory = _create_default_diagnostics_agent_factory(
            channel, _pat
        )

    if worker_agent_factory is None:
        worker_agent_factory = _create_default_worker_agent_factory(channel)

    central_server_metadata = _CENTRAL_SERVER_METADATA_BASE | {"x-pat": _pat}

    if session_agent is None:
        agent_container.session = SessionAgentGrpc(
            channel, metadata=central_server_metadata
        )
    if configuration_agent is None:
        agent_container.system_configuration = SystemConfigurationAgentGrpc(
            channel, metadata=central_server_metadata
        )
    agent_container.trigger = TriggerAgentGrpc(
        channel, metadata=central_server_metadata
    )
    return QuelwareClient(
        agent=agent_container,
        health_agent_factory=health_agent_factory,
        resource_agent_factory=resource_agent_factory,
        instrument_agent_factory=instrument_agent_factory,
        diagnostics_agent_factory=diagnostics_agent_factory,
        worker_agent_factory=worker_agent_factory,
        close_handlers=[channel.close],
        active_units_only=active_units_only,
    )
