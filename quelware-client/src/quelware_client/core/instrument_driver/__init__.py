import logging
import time
from collections.abc import Sequence
from typing import Generic, TypeAlias, TypeVar, overload

from quelware_core.entities.directives import (
    Directive,
    FixedTimelineDirective,
    SetFixedTimeline,
)
from quelware_core.entities.instrument import (
    ConfigVariant,
    FixedTimelineConfig,
    FixedTimelineProfile,
    InstrumentDefinition,
    InstrumentInfo,
    InstrumentMode,
    ProfileVariant,
)
from quelware_core.entities.resource import ResourceId, extract_unit_label
from quelware_core.entities.result import (
    ResultContainer,
)
from quelware_core.entities.session import SessionToken

from quelware_client.core import Session
from quelware_client.core._session import RESULT_WAIT_TIMEOUT_SEC
from quelware_client.core.interfaces.instrument_agent import InstrumentAgent

logger = logging.getLogger(__name__)


def _timeline_size(sent: Sequence[Directive]) -> tuple[int, int] | None:
    """How many waveform events the timelines among ``sent`` place and how many samples
    their waveform libraries hold; None without a timeline."""
    timelines = [d for d in sent if isinstance(d, SetFixedTimeline)]
    if not timelines:
        return None
    events = sum(len(t.events) for t in timelines)
    samples = sum(len(w.iq_array) for t in timelines for w in t.waveform_library)
    return events, samples


D = TypeVar("D", bound="Directive")
C = TypeVar("C", bound="ConfigVariant")
P = TypeVar("P", bound="ProfileVariant")


class InstrumentDriver(Generic[D, C, P]):
    """Configure one deployed instrument, within the session it belongs to.

    Build one with `create_instrument_driver_fixed_timeline()`. Its settings
    take effect when the session triggers it; see `Session.trigger()`.
    """

    def __init__(  # noqa: PLR0913
        self,
        session_token: SessionToken,
        instrument_id: ResourceId,
        port_id: ResourceId,
        definition: InstrumentDefinition[P],
        config: C,
        instrument_agent: InstrumentAgent,
        session: Session,
    ):
        self._token = session_token
        self._id = instrument_id
        self._port_id = port_id
        self._definition = definition
        self._config = config
        self._agent = instrument_agent
        # the session knows which instruments can be waited for
        self._session = session

    @overload
    async def apply(self, directive: D) -> bool: ...

    @overload
    async def apply(self, directive: Sequence[D]) -> bool: ...

    async def apply(self, directive) -> bool:
        """Send one directive, or a sequence of them, to the instrument.

        A directive sets the instrument's frequency, its timeline and the like.
        The unit keeps them, and puts them on the device at the next trigger of
        the instrument. Applying after a run means the run's result can no
        longer be fetched. Returns True once the unit has taken them.
        """
        sent = directive if isinstance(directive, Sequence) else [directive]
        started = time.monotonic()
        taken = await self._agent.configure(self._token, self._id, sent)
        size = _timeline_size(sent)
        if size is not None:
            logger.info(
                "applied a timeline of %d events and %d waveform samples to %s (%s) "
                "in %.2f s",
                *size,
                self._port_id,
                self._definition.alias,
                time.monotonic() - started,
            )
        return taken

    async def initialize(self):
        """Initialize the instrument. See `Session.initialize`."""
        await self._session.initialize([self._id])

    @property
    def instrument_config(self) -> C:
        """The hardware timing of the instrument, such as its sampling period."""
        return self._config

    async def fetch_result(self) -> ResultContainer:
        """Fetch the result of the instrument. See `Session.fetch_result`."""
        return await self._session.fetch_result(self._id)

    async def wait_for_result(
        self, timeout_sec: float | None = RESULT_WAIT_TIMEOUT_SEC
    ) -> ResultContainer:
        """Block until the result is ready, retrying transient fetch timeouts.

        ``timeout_sec`` caps the total client-side wait, 10 minutes by default;
        ``None`` is unlimited.
        See `Session.wait_for_result`.
        """
        return await self._session.wait_for_result(self._id, timeout_sec)


FixedTimelineInstrumentDriver: TypeAlias = InstrumentDriver[
    FixedTimelineDirective,
    FixedTimelineConfig,
    FixedTimelineProfile,
]


def create_instrument_driver_fixed_timeline(
    session: Session, instrument_info: InstrumentInfo
) -> FixedTimelineInstrumentDriver:
    """Create a driver for a fixed-timeline instrument of the session.

    Args:
        session: An open session that holds the instrument.
        instrument_info: The instrument, as `Session.deploy_instruments()` or
            the instrument resolver returns it.

    Raises:
        ValueError: If the instrument is not in fixed-timeline mode, or not
            held by the session.
    """
    if instrument_info.definition.mode is not InstrumentMode.FIXED_TIMELINE:
        raise ValueError(
            f"Instrument mode is mismatched: '{instrument_info.definition.mode}' "
            f"(expected '{InstrumentMode.FIXED_TIMELINE}')"
        )
    if instrument_info.id not in session.available_resource_ids:
        raise ValueError(
            f"instrument '{instrument_info.id}' is not availble in the session "
            f"with token '{session.token}'."
        )

    return InstrumentDriver(
        session.token,
        instrument_info.id,
        instrument_info.port_id,
        instrument_info.definition,
        instrument_info.config,
        session.agent_container.instrument(extract_unit_label(instrument_info.id)),
        session,
    )


__all__ = ["InstrumentDriver"]
