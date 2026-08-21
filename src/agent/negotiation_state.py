from enum import Enum
from dataclasses import dataclass, field
from typing import Optional
from datetime import datetime


class NegotiationState(str, Enum):
    PENDING = "pending"       # bill extracted, email not yet sent
    SENT = "sent"             # first negotiation email sent
    WAITING = "waiting"       # awaiting vendor reply
    COUNTERED = "countered"   # vendor replied; agent preparing counter or accepting
    RESOLVED = "resolved"     # negotiation complete (success or failure)
    TIMED_OUT = "timed_out"   # vendor never replied within SLA
    ERROR = "error"           # unrecoverable error (bad image, extraction failed, etc.)


class NegotiationOutcome(str, Enum):
    SUCCESS = "success"           # got a discount or cancellation
    PARTIAL = "partial"           # small concession, kept service
    FAILED = "failed"             # vendor refused all concessions
    CANCELLED = "cancelled"       # user requested cancellation; vendor confirmed
    TIMED_OUT = "timed_out"       # no reply after SLA


VALID_TRANSITIONS: dict[NegotiationState, list[NegotiationState]] = {
    NegotiationState.PENDING:   [NegotiationState.SENT, NegotiationState.ERROR],
    NegotiationState.SENT:      [NegotiationState.WAITING, NegotiationState.ERROR],
    NegotiationState.WAITING:   [NegotiationState.COUNTERED, NegotiationState.TIMED_OUT, NegotiationState.ERROR],
    NegotiationState.COUNTERED: [NegotiationState.RESOLVED, NegotiationState.WAITING, NegotiationState.ERROR],
    NegotiationState.RESOLVED:  [],
    NegotiationState.TIMED_OUT: [NegotiationState.RESOLVED],
    NegotiationState.ERROR:     [],  # terminal — user must restart
}


def validate_transition(current: NegotiationState, next_state: NegotiationState) -> None:
    allowed = VALID_TRANSITIONS.get(current, [])
    if next_state not in allowed:
        raise ValueError(
            f"Invalid state transition: {current} -> {next_state}. "
            f"Allowed: {[s.value for s in allowed]}"
        )


@dataclass
class HistoryEntry:
    timestamp: str
    actor: str          # "agent" | "vendor" | "system"
    message_summary: str

    def to_dict(self) -> dict:
        return {
            "timestamp": self.timestamp,
            "actor": self.actor,
            "message_summary": self.message_summary,
        }


@dataclass
class NegotiationRecord:
    id: str
    user_id: str
    vendor_name: str
    original_amount: float
    state: NegotiationState = NegotiationState.PENDING
    current_offer: Optional[float] = None
    thread_id: Optional[str] = None
    history: list[HistoryEntry] = field(default_factory=list)
    created_at: Optional[str] = None
    updated_at: Optional[str] = None
    resolution_summary: Optional[str] = None
    vendor_email: Optional[str] = None
    billing_terms: Optional[str] = None
    round_count: int = 0        # track negotiation rounds; cap at 2 per spec

    def add_history(self, actor: str, summary: str) -> None:
        self.history.append(HistoryEntry(
            timestamp=datetime.utcnow().isoformat(),
            actor=actor,
            message_summary=summary,
        ))

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "user_id": self.user_id,
            "vendor_name": self.vendor_name,
            "original_amount": self.original_amount,
            "state": self.state.value,
            "current_offer": self.current_offer,
            "thread_id": self.thread_id,
            "history": [h.to_dict() for h in self.history],
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "resolution_summary": self.resolution_summary,
            "vendor_email": self.vendor_email,
            "billing_terms": self.billing_terms,
            "round_count": self.round_count,
        }
