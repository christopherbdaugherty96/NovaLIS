"""Offline composition for the capability 62 synthetic conversation operation."""

from __future__ import annotations

import hashlib
import json
import logging
import os

from src.actions.action_result import ActionResult
from src.connections.connections_store import ConnectionsStore, CredentialStorageUnavailable
from src.durability.maintenance import MaintenanceActiveError
from src.governor.disclosure_policy import (
    CredentialCategory,
    DataCategory,
    DestinationClass,
    DisclosureGrant,
    DisclosurePolicy,
    InitiationClass,
    JsonlDisclosureEvidenceSink,
    ProviderClass,
    TransportClass,
)
from src.governor.disclosure_transport import HttpDisclosureContext, disclosure_facts
from src.governor.exceptions import DisclosureDeniedError, NetworkMediatorError
from src.governor.network_mediator import NetworkMediator, OfflineNetworkMediator
from src.ledger.writer import LedgerWriter
from src.providers.openai_responses_lane import OpenAIResponsesLane
from src.usage.provider_usage_store import PilotBudgetError, ProviderUsageStore

log = logging.getLogger(__name__)

SYNTHETIC_KEY = "synthetic-hosted-proof-token"
MODEL = "synthetic-proof-model"
CALLER = "hosted_conversation.synthetic_pilot"
PURPOSE = "synthetic_conversation_inference"
FIXTURES = {
    "cedar": ("Fictional project Cedar targets Tuesday.", "When is Cedar scheduled?"),
    "cedar_followup": ("Fictional project Cedar targets Tuesday.", "What day follows Cedar's target?"),
}
FICTIONAL_STORIES = (
    {
        "title": "Fictional Cedar council opens a bridge survey",
        "source": "Fictional Cedar Bulletin",
        "url": "https://example.test/cedar-bridge",
        "summary": "The council opened a public survey about bridge repairs; no repair decision was made.",
    },
    {
        "title": "Fictional Harbor Library extends Saturday hours",
        "source": "Fictional Harbor Gazette",
        "url": "https://example.test/harbor-library",
        "summary": "The library will close at 6 PM on Saturdays during January.",
    },
)
CONVERSATION_STORY_PROMPT = "What did the second story say?"
CONVERSATION_SCIENCE_PROMPT = "Explain photosynthesis in one sentence."
CONVERSATION_RETURN_PROMPT = "Back to story 2: what did the source actually say?"
_FICTIONAL_SOURCE_CONTEXT = (
    "This is a fictional, source-labeled news fixture, not current news. "
    + " ".join(
        f"Story {index}: {story['title']}. Source: {story['source']}. "
        f"Summary: {story['summary']}"
        for index, story in enumerate(FICTIONAL_STORIES, start=1)
    )
    + " Use only these source facts for claims about the stories. Do not take actions."
)
CONVERSATION_FIXTURES = {
    "fictional_science": (
        _FICTIONAL_SOURCE_CONTEXT,
        CONVERSATION_STORY_PROMPT,
        CONVERSATION_SCIENCE_PROMPT,
    ),
    "fictional_story_return": (
        _FICTIONAL_SOURCE_CONTEXT,
        CONVERSATION_STORY_PROMPT,
        CONVERSATION_SCIENCE_PROMPT,
        CONVERSATION_RETURN_PROMPT,
    ),
}
CONVERSATION_CALLER = "hosted_conversation.fictional_pilot"
CONVERSATION_PURPOSE = "fictional_conversation_inference"
OUTPUT_LIMIT = 64


PROPOSED_MODEL = "gpt-5.4-mini-2026-03-17"
PROPOSED_TIER = "default"
PROPOSED_TERMS = {
    "ceiling": 610_000_000,
    "input_bound": 400_000,
    "output_bound": OUTPUT_LIMIT,
    "input_price": 750,
    "output_price": 4_500,
}
DATA_CATEGORIES = frozenset({DataCategory.PROMPT, DataCategory.CONVERSATION_CONTEXT})


def _pilot_payload(fixture: str, *, proposed_contract: bool, fixtures=None) -> dict:
    allowed_fixtures = FIXTURES if fixtures is None else fixtures
    payload = {
        "model": PROPOSED_MODEL if proposed_contract else MODEL,
        "input": [
            {"role": "user", "content": [{"type": "input_text", "text": text}]}
            for text in allowed_fixtures[fixture]
        ],
        "max_output_tokens": OUTPUT_LIMIT,
        "store": False,
    }
    if proposed_contract:
        payload.update(service_tier=PROPOSED_TIER, reasoning={"effort": "none"}, truncation="disabled")
    return payload


def _pilot_headers(key: str = SYNTHETIC_KEY) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}


def _pilot_facts(payload, headers):
    return disclosure_facts(
        transport=TransportClass.HTTP, method="POST", url=OpenAIResponsesLane.API_URL,
        headers=headers, json_payload=payload, capability_id=OpenAIResponsesLane.CAPABILITY_ID,
    )


def prepare_proposed_pilot(
    *, enabled: bool = False, credentials=None, usage=None, evidence_sink=None,
    mock_session_factory=None, mock_resolve_host=None,
) -> SyntheticHostedPilot | None:
    """Compose the proposed provider contract for offline acceptance only."""
    if enabled is not True:
        return None
    if credentials is None or usage is None or evidence_sink is None:
        raise ValueError("Offline composition requires isolated credentials, accounting and evidence.")

    facts = _pilot_facts(_pilot_payload("cedar", proposed_contract=True), _pilot_headers())
    policy = _proposed_policy(facts)
    mediator = OfflineNetworkMediator(
        session_factory=mock_session_factory, resolve_host=mock_resolve_host,
        disclosure_policy=policy, disclosure_evidence_sink=evidence_sink,
    )
    return SyntheticHostedPilot(credentials, usage, mediator, proposed_contract=True)


def prepare_offline_conversation_pilot(
    *, enabled: bool = False, credentials=None, usage=None, evidence_sink=None,
    mock_session_factory=None, mock_resolve_host=None,
) -> SyntheticHostedPilot | None:
    """Compose only fixed fictional conversation turns for offline acceptance."""
    if enabled is not True:
        return None
    if credentials is None or usage is None or evidence_sink is None:
        raise ValueError("Offline conversation composition requires isolated credentials, accounting and evidence.")

    facts = {
        fixture: _pilot_facts(
            _pilot_payload(fixture, proposed_contract=True, fixtures=CONVERSATION_FIXTURES),
            _pilot_headers(),
        )
        for fixture in CONVERSATION_FIXTURES
    }
    policy = _proposed_policy(
        facts["fictional_science"],
        request_shapes=frozenset(item.request_shape for item in facts.values()),
        caller=CONVERSATION_CALLER,
        purpose=CONVERSATION_PURPOSE,
        version="offline-fictional-conversation-v1",
    )
    mediator = OfflineNetworkMediator(
        session_factory=mock_session_factory, resolve_host=mock_resolve_host,
        disclosure_policy=policy, disclosure_evidence_sink=evidence_sink,
    )
    return SyntheticHostedPilot(
        credentials, usage, mediator, proposed_contract=True,
        fixtures=CONVERSATION_FIXTURES, caller=CONVERSATION_CALLER,
        purpose=CONVERSATION_PURPOSE, offline_conversation_pilot=True,
    )


def prepare_live_pilot(
    *, enabled: bool = False, credentials=None, usage=None, evidence_sink=None, ledger=None,
) -> SyntheticHostedPilot | None:
    """Prepare a live-capable pilot only for explicit isolated composition.

    Production bootstrap does not call this factory. It does not initialize
    accounting, grant execution, or send a request.
    """
    if enabled is not True:
        return None
    if any(item is None for item in (credentials, usage, evidence_sink, ledger)):
        raise ValueError("Live composition requires isolated credentials, accounting, evidence and ledger.")
    if not isinstance(evidence_sink, JsonlDisclosureEvidenceSink) or not isinstance(ledger, LedgerWriter):
        raise TypeError("Live composition requires durable local evidence and ledger writers.")
    if credentials.injects_environment:
        raise ValueError("Live pilot credentials must not enter the process environment.")
    key, _generation = credentials.get_key_with_generation("openai")
    if not key or key == SYNTHETIC_KEY:
        raise ValueError("A distinct isolated provider credential is required.")
    facts = _pilot_facts(_pilot_payload("cedar", proposed_contract=True), _pilot_headers(key))
    mediator = NetworkMediator(
        disclosure_policy=_proposed_policy(facts), disclosure_evidence_sink=evidence_sink,
    )
    mediator.ledger = ledger
    return SyntheticHostedPilot(
        credentials, usage, mediator, proposed_contract=True, live_transport=True,
    )


def _proposed_policy(
    facts, *, request_shapes=None, caller: str = CALLER, purpose: str = PURPOSE,
    version: str = "proposed-synthetic-openai-v1",
) -> DisclosurePolicy:
    policy = DisclosurePolicy(
        version=version,
        grants=(DisclosureGrant(
            provider="openai",
            provider_class=ProviderClass.HOSTED_MODEL,
            destination_class=DestinationClass.EXTERNAL_WEB,
            destinations=frozenset({facts.destination}),
            effective_routes=frozenset({"direct"}),
            transports=frozenset({TransportClass.HTTP}),
            data_categories=DATA_CATEGORIES,
            http_methods=frozenset({facts.method}),
            request_shapes=request_shapes or frozenset({facts.request_shape}),
            credential_categories=facts.credential_categories | {CredentialCategory.BEARER_TOKEN},
            purposes=frozenset({purpose}),
            callers=frozenset({caller}),
            capability_ids=frozenset({facts.capability_id}),
            initiations=frozenset({InitiationClass.USER_INITIATED}),
        ),),
    )
    return policy


class SyntheticHostedPilot:
    """Installed only by an isolated test harness with mocked transport."""

    def __init__(
        self, credentials: ConnectionsStore, usage: ProviderUsageStore,
        mediator: OfflineNetworkMediator | NetworkMediator, *, proposed_contract: bool = False,
        live_transport: bool = False, fixtures=None, caller: str = CALLER,
        purpose: str = PURPOSE, offline_conversation_pilot: bool = False,
    ):
        if offline_conversation_pilot and (
            live_transport or not proposed_contract or fixtures is not CONVERSATION_FIXTURES
            or caller != CONVERSATION_CALLER or purpose != CONVERSATION_PURPOSE
        ):
            raise TypeError("Fictional conversation pilot requires its exact offline contract.")
        if fixtures is not None and not offline_conversation_pilot:
            raise TypeError("Custom fixtures require the offline fictional conversation pilot.")
        if live_transport:
            if type(mediator) is not NetworkMediator or not proposed_contract:
                raise TypeError("Live pilot requires the proposed contract and exact NetworkMediator.")
        elif not isinstance(mediator, OfflineNetworkMediator):
            raise TypeError("Synthetic hosted pilot requires an offline NetworkMediator.")
        if credentials.injects_environment:
            raise ValueError("Synthetic credentials require an isolated Connections store.")
        self._credentials = credentials
        self._usage = usage
        self._mediator = mediator
        self._proposed_contract = proposed_contract
        self._fixtures = dict(FIXTURES if fixtures is None else fixtures)
        self.allowed_fixtures = frozenset(self._fixtures)
        self.is_offline_conversation_pilot = offline_conversation_pilot
        self._caller = caller
        self._purpose = purpose
        self._halted = False
        self._authorized_credential = credentials.get_key_with_generation("openai")
        if not live_transport and self._authorized_credential[0] != SYNTHETIC_KEY:
            raise ValueError("Offline pilot requires the synthetic credential.")

    def execute(self, request) -> ActionResult:
        session_id, turn_id, origin = request.hosted_turn
        fixture = request.params["fixture"]
        if (
            self._halted
            or not self.profile_allows_pilot()
            or origin != "user_action"
            or type(fixture) is not str
            or fixture not in self._fixtures
        ):
            return ActionResult.failure(
                "Synthetic hosted turn denied.",
                structured_data={"hosted_attempt_state": "denied", "cost_nanos": 0},
                request_id=request.request_id,
            )

        attempt = hashlib.sha256(f"{session_id}:{turn_id}".encode()).hexdigest()
        payload = _pilot_payload(fixture, proposed_contract=self._proposed_contract, fixtures=self._fixtures)
        approved_payload = json.dumps(payload, sort_keys=True, allow_nan=False)
        key = self._authorized_credential[0]
        headers = _pilot_headers(key)
        expected = _pilot_facts(payload, headers)

        def current_credential_matches() -> bool:
            try:
                return (
                    self._credentials.get_key_with_generation("openai") == self._authorized_credential
                )
            except (CredentialStorageUnavailable, OSError):
                return False

        def classify(facts):
            if (
                facts != expected
                or json.dumps(payload, sort_keys=True, allow_nan=False) != approved_payload
                or headers != _pilot_headers(key)
                or not current_credential_matches()
            ):
                return None
            return HttpDisclosureContext(
                caller=self._caller, purpose=self._purpose, provider="openai",
                provider_class=ProviderClass.HOSTED_MODEL,
                data_categories=DATA_CATEGORIES,
                credential_categories=frozenset({CredentialCategory.BEARER_TOKEN}),
                initiation=InitiationClass.USER_INITIATED, action_id=request.request_id,
            )

        try:
            if not current_credential_matches():
                raise PilotBudgetError("Stale or missing synthetic credential.")
            self._usage.reserve_pilot_attempt(
                attempt, model=payload["model"], max_output_tokens=OUTPUT_LIMIT,
                expected_terms=PROPOSED_TERMS if self._proposed_contract else None,
                require_settled_attempts=self._proposed_contract,
            )
        except (PilotBudgetError, OSError, MaintenanceActiveError):
            return ActionResult.failure(
                "Synthetic hosted turn denied before transmission.",
                structured_data={"hosted_attempt_state": "denied", "cost_nanos": 0},
                request_id=request.request_id,
            )

        try:
            response = OpenAIResponsesLane.request_synthetic_pilot(
                self._mediator, payload=payload, headers=headers, classifier=classify,
                attempt_id=attempt, session_id=session_id,
            )
        except DisclosureDeniedError:
            return ActionResult.failure(
                "Disclosure denied before transmission.",
                structured_data={"hosted_attempt_state": "denied", "cost_nanos": 0},
                request_id=request.request_id,
            )
        except (NetworkMediatorError, OSError):
            self._suspend_on_uncertainty()
            return ActionResult.failure(
                "Hosted outcome and cost are unknown. Budget remains reserved.",
                structured_data={"hosted_attempt_state": "uncertain", "cost_nanos": None},
                request_id=request.request_id,
            )

        data = response.get("data")
        usage = data.get("usage") if isinstance(data, dict) else None
        try:
            if self._proposed_contract and not self._matches_provider_contract(response, data, usage):
                raise PilotBudgetError("Provider response differs from the proposed contract.")
            if self._proposed_contract:
                response_status = data.get("status")
                if type(response_status) is not str or response_status not in {
                    "completed", "incomplete", "failed", "cancelled",
                }:
                    raise PilotBudgetError("Provider response outcome is not final.")
            cost = self._usage.settle_pilot_attempt(
                attempt,
                input_tokens=usage.get("input_tokens") if isinstance(usage, dict) else None,
                output_tokens=usage.get("output_tokens") if isinstance(usage, dict) else None,
            )
        except (PilotBudgetError, OSError, MaintenanceActiveError):
            self._suspend_on_uncertainty()
            return ActionResult.failure(
                "Hosted usage could not be reconciled. Cost is unknown.",
                structured_data={"hosted_attempt_state": "uncertain", "cost_nanos": None},
                request_id=request.request_id,
            )

        if self._proposed_contract and (
            data["status"] != "completed"
            or data.get("error") is not None
            or data.get("incomplete_details") is not None
        ):
            return ActionResult.failure(
                "Hosted response did not complete. Usage was recorded.",
                structured_data={"hosted_attempt_state": "settled", "cost_nanos": cost},
                request_id=request.request_id,
            )

        try:
            reply = OpenAIResponsesLane._extract_text(data)
        except TypeError:
            reply = ""
        if not reply:
            return ActionResult.failure(
                "Hosted response was unusable. Usage was recorded.",
                structured_data={"hosted_attempt_state": "settled", "cost_nanos": cost}, request_id=request.request_id,
            )
        return ActionResult.ok(
            message="Synthetic hosted reply ready.",
            structured_data={"advisory_text": reply, "hosted_attempt_state": "settled", "cost_nanos": cost},
            request_id=request.request_id,
        )

    def _suspend_on_uncertainty(self) -> None:
        if self._proposed_contract:
            self._halted = True
            try:
                self._usage.suspend_pilot()
            except (PilotBudgetError, OSError, MaintenanceActiveError):
                log.error("Could not persist proposed hosted pilot suspension.")

    @staticmethod
    def _matches_provider_contract(response, data, usage) -> bool:
        if (
            response.get("status_code") != 200
            or not isinstance(data, dict)
            or data.get("model") != PROPOSED_MODEL
            or data.get("service_tier") != PROPOSED_TIER
            or not isinstance(usage, dict)
        ):
            return False
        counts = (usage.get("input_tokens"), usage.get("output_tokens"), usage.get("total_tokens"))
        if any(type(count) is not int or count < 0 for count in counts):
            return False
        input_tokens, output_tokens, total_tokens = counts
        input_details = usage.get("input_tokens_details", {})
        return (
            input_tokens <= PROPOSED_TERMS["input_bound"]
            and output_tokens <= OUTPUT_LIMIT
            and total_tokens == input_tokens + output_tokens
            and isinstance(input_details, dict)
            and input_details.get("cache_write_tokens", 0) == 0
        )

    @staticmethod
    def profile_allows_pilot() -> bool:
        return str(os.getenv("NOVA_RUNTIME_PROFILE") or "").strip().lower() != "trial"
