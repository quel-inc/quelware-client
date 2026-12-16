from collections.abc import Collection

import quelware_core.pb.quelware.resource.v1 as pb_res
from grpclib import GRPCError
from grpclib.client import Channel
from grpclib.const import Status
from grpclib.exceptions import StreamTerminatedError
from quelware_core.entities.instrument import (
    InstrumentDefinition,
    InstrumentInfo,
)
from quelware_core.entities.port import PortInfo
from quelware_core.entities.resource import ResourceId, ResourceInfo
from quelware_core.entities.session import SessionToken
from quelware_core.pb_converter.instrument import (
    instrument_definition_to_pb,
    instrument_from_pb,
)
from quelware_core.pb_converter.port import port_role_from_pb
from quelware_core.pb_converter.resource import resource_info_from_pb

from quelware_client.core.exceptions import UnitUnreachableError
from quelware_client.core.interfaces.resource_agent import ResourceAgent
from quelware_client.infra._grpc_retry import call_with_retry
from quelware_client.infra._timeouts import CALL_TIMEOUT_SEC


class ResourceAgentGrpc(ResourceAgent):
    def __init__(self, grpc_channel: Channel, metadata=None):
        self._channel = grpc_channel
        self._service = pb_res.ResourceServiceStub(
            self._channel, metadata=metadata, timeout=CALL_TIMEOUT_SEC
        )

    async def list_resource_infos(self) -> list[ResourceInfo]:
        req = pb_res.ListResourcesRequest()
        try:
            resp = await call_with_retry(
                lambda: self._service.list_resources(req), idempotent=True
            )
        except GRPCError as e:
            if e.status in (Status.UNAVAILABLE, Status.DEADLINE_EXCEEDED):
                raise UnitUnreachableError(e.message) from e
            raise
        except (StreamTerminatedError, TimeoutError, OSError) as e:
            raise UnitUnreachableError(repr(e)) from e
        return [resource_info_from_pb(r) for r in resp.resources]

    async def deploy_instruments(
        self,
        port_id: ResourceId,
        definitions: Collection[InstrumentDefinition],
        append: bool,
        session_token: SessionToken,
    ) -> list[InstrumentInfo]:
        definitions_pb = list(map(instrument_definition_to_pb, definitions))
        req = pb_res.DeployInstrumentsRequest(
            port_id=port_id,
            definitions=definitions_pb,
            append=append,
        )
        metadata = dict(self._service.metadata or {})
        metadata["x-session-token"] = str(session_token)
        resp = await call_with_retry(
            lambda: self._service.deploy_instruments(req, metadata=metadata)
        )
        insts = list(map(instrument_from_pb, resp.instruments))
        return insts

    async def discard_instruments(
        self, port_id: ResourceId, session_token: SessionToken
    ) -> None:
        req = pb_res.DiscardInstrumentsRequest(port_id=port_id)
        metadata = dict(self._service.metadata or {})
        metadata["x-session-token"] = str(session_token)
        await call_with_retry(
            lambda: self._service.discard_instruments(req, metadata=metadata)
        )

    async def get_port_info(self, resource_id: ResourceId) -> PortInfo:
        req = pb_res.GetPortRequest(id=resource_id)
        resp = await call_with_retry(
            lambda: self._service.get_port(req), idempotent=True
        )
        if resp.port is None:
            raise ValueError("port is not set.")
        return PortInfo(
            id=ResourceId(resp.port.id), role=port_role_from_pb(resp.port.role)
        )

    async def get_instrument_info(self, resource_id: ResourceId) -> InstrumentInfo:
        req = pb_res.GetInstrumentRequest(id=resource_id)
        resp = await call_with_retry(
            lambda: self._service.get_instrument(req), idempotent=True
        )
        if resp.instrument is None:
            raise ValueError("instrument is not set.")
        return instrument_from_pb(resp.instrument)

    async def list_locked_resources(
        self, session_token: SessionToken
    ) -> list[ResourceId]:
        req = pb_res.ListLockedResourcesRequest()
        metadata = dict(self._service.metadata or {})
        metadata["x-session-token"] = str(session_token)
        resq = await call_with_retry(
            lambda: self._service.list_locked_resources(req, metadata=metadata),
            idempotent=True,
        )
        return list(ResourceId(rid) for rid in resq.resource_ids)


__all__ = ["ResourceAgentGrpc"]
