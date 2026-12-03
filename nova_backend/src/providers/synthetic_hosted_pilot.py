"""Offline composition for the capability 62 synthetic conversation operation."""

from __future__ import annotations

import hashlib
import json
import os

from src.actions.action_result import ActionResult
from src.connections.connections_store import ConnectionsStore, CredentialStorageUnavailable
from src.durability.maintenance import MaintenanceActiveError
from src.governor.disclosure_policy import (
    CredentialCategory,
    DataCategory,
    InitiationClass,
    ProviderClass,
    TransportClass,
)
from src.governor.disclosure_transport import HttpDisclosureContext, disclosure_facts
from src.governor.exceptions import DisclosureDeniedError, NetworkMediatorError
from src.governor.network_mediator import OfflineNetworkMediator
from src.providers.openai_responses_lane import OpenAIResponsesLane
from src.usage.provider_usage_store import PilotBudgetError, ProviderUsageStore

SYNTHETIC_KEY = "synthetic-hosted-proof-token"
MODEL = "synthetic-proof-model"
CALLER = "hosted_conversation.synthetic_pilot"
PURPOSE = "synthetic_conversation_inference"
FIXTURES = {
    "cedar": ("Fictional project Cedar targets Tuesday.", "When is Cedar scheduled?"),
    "cedar_followup": ("Fictional project Cedar targets Tuesday.", "What day follows Cedar's target?"),
}
OUTPUT_LIMIT = 64


class SyntheticHostedPilot:
    """Installed only by an isolated test harness with mocked transport."""

    def __init__(self, credentials: ConnectionsStore, usage: ProviderUsageStore, mediator: OfflineNetworkMediator):
        if not isinstance(mediator, OfflineNetworkMediator):
            raise TypeError("Synthetic hosted pilot requires an offline NetworkMediator.")
        if credentials.injects_environment:
            raise ValueError("Synthetic credentials require an isolated Connections store.")
        self._credentials = credentials
        self._usage = usage
        self._mediator = mediator
        self._authorized_credential = credentials.get_key_with_generation("openai")

    def execute(self, request) -> ActionResult:
        session_id, turn_id, origin = request.hosted_turn
        fixture = request.params["fixture"]
        if (
            not self.profile_allows_pilot()
            or origin != "user_action"
            or type(fixture) is not str
            or fixture not in FIXTURES
        ):
            return ActionResult.failure(
                "Synthetic hosted turn denied.",
                structured_data={"hosted_attempt_state": "denied", "cost_nanos": 0},
                request_id=request.request_id,
            )

        attempt = hashlib.sha256(f"{session_id}:{turn_id}".encode()).hexdigest()
        url = OpenAIResponsesLane.API_URL
        payload = {
            "model": MODEL,
            "input": [
                {"role": "user", "content": [{"type": "input_text", "text": text}]}
                for text in FIXTURES[fixture]
            ],
            "max_output_tokens": OUTPUT_LIMIT,
            "store": False,
        }
        # Bind the exact approved values as well as the mediator's value-free shape.
        approved_payload = json.dumps(payload, sort_keys=True, allow_nan=False)
        headers = {"Authorization": f"Bearer {SYNTHETIC_KEY}", "Content-Type": "application/json"}
        expected = disclosure_facts(
            transport=TransportClass.HTTP, method="POST", url=url, headers=headers,
            json_payload=payload, capability_id=62,
        )

        def current_credential_matches() -> bool:
            try:
                return (
                    self._authorized_credential[0] == SYNTHETIC_KEY
                    and self._credentials.get_key_with_generation("openai") == self._authorized_credential
                )
            except (CredentialStorageUnavailable, OSError):
                return False

        def classify(facts):
            if (
                facts != expected
                or json.dumps(payload, sort_keys=True, allow_nan=False) != approved_payload
                or headers != {"Authorization": f"Bearer {SYNTHETIC_KEY}", "Content-Type": "application/json"}
                or not current_credential_matches()
            ):
                return None
            return HttpDisclosureContext(
                caller=CALLER, purpose=PURPOSE, provider="openai",
                provider_class=ProviderClass.HOSTED_MODEL,
                data_categories=frozenset({DataCategory.PROMPT, DataCategory.CONVERSATION_CONTEXT}),
                credential_categories=frozenset({CredentialCategory.BEARER_TOKEN}),
                initiation=InitiationClass.USER_INITIATED, action_id=request.request_id,
            )

        try:
            if not current_credential_matches():
                raise PilotBudgetError("Stale or missing synthetic credential.")
            self._usage.reserve_pilot_attempt(attempt, model=MODEL, max_output_tokens=OUTPUT_LIMIT)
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
            return ActionResult.failure(
                "Hosted outcome and cost are unknown. Budget remains reserved.",
                structured_data={"hosted_attempt_state": "uncertain", "cost_nanos": None},
                request_id=request.request_id,
            )

        data = response.get("data")
        usage = data.get("usage") if isinstance(data, dict) else None
        try:
            cost = self._usage.settle_pilot_attempt(
                attempt,
                input_tokens=usage.get("input_tokens") if isinstance(usage, dict) else None,
                output_tokens=usage.get("output_tokens") if isinstance(usage, dict) else None,
            )
        except (PilotBudgetError, OSError, MaintenanceActiveError):
            return ActionResult.failure(
                "Hosted usage could not be reconciled. Cost is unknown.",
                structured_data={"hosted_attempt_state": "uncertain", "cost_nanos": None},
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

    @staticmethod
    def profile_allows_pilot() -> bool:
        return str(os.getenv("NOVA_RUNTIME_PROFILE") or "").strip().lower() != "trial"
