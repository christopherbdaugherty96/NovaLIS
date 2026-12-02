"""Offline contract for one proposed hosted conversation disclosure.

The synthetic caller, grants and transport substitutes live in tests. No runtime
caller imports this proof or receives a grant from it.
"""
from __future__ import annotations

import json
import socket
from dataclasses import replace
from types import SimpleNamespace

import pytest
from src.api.connections_api import _health_check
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
    VerifiedLocalEvidenceTarget,
)
from src.governor.disclosure_transport import HttpDisclosureContext, disclosure_facts
from src.governor.exceptions import DisclosureDeniedError
from src.governor.network_mediator import NetworkMediator
from src.ledger.writer import LedgerWriter

INFERENCE = "https://api.openai.com/v1/responses"
HEALTH = "https://api.openai.com/v1/models"
CAPABILITY = 63  # Existing registry identity for exercising the mediator in isolation.
SECRET = "synthetic-hosted-proof-token"
CONTEXT = "Fictional project Cedar targets Tuesday."
PROMPT = "Which day did I say Cedar targets?"
VERSION = "hosted-conversation-synthetic-proof-v1"
CREDENTIALS = frozenset({CredentialCategory.BEARER_TOKEN})
DATA = frozenset({DataCategory.PROMPT, DataCategory.CONVERSATION_CONTEXT})
CALLER = "hosted_conversation.synthetic_proof"
PURPOSE = "synthetic_conversation_inference"


def _headers():
    return {"Authorization": f"Bearer {SECRET}", "Content-Type": "application/json"}


def _payload():
    return {
        "model": "synthetic-proof-model",
        "input": [
            {"role": "user", "content": [{"type": "input_text", "text": CONTEXT}]},
            {"role": "user", "content": [{"type": "input_text", "text": PROMPT}]},
        ],
        "max_output_tokens": 64,
        "store": False,
    }


def _grant(*, facts, caller, purpose, data):
    return DisclosureGrant(
        provider="openai",
        provider_class=ProviderClass.HOSTED_MODEL,
        destination_class=DestinationClass.EXTERNAL_WEB,
        destinations=frozenset({facts.destination}),
        effective_routes=frozenset({"direct"}),
        transports=frozenset({TransportClass.HTTP}),
        data_categories=data,
        http_methods=frozenset({facts.method}),
        request_shapes=frozenset({facts.request_shape}),
        # The existing heuristic also tags max_output_tokens as an origin
        # credential. Admit that structural classification for this shape only.
        credential_categories=facts.credential_categories | CREDENTIALS,
        purposes=frozenset({purpose}),
        callers=frozenset({caller}),
        capability_ids=frozenset({facts.capability_id}),
        initiations=frozenset({InitiationClass.USER_INITIATED}),
    )


def _inference_facts():
    return disclosure_facts(
        transport=TransportClass.HTTP,
        method="POST",
        url=INFERENCE,
        headers=_headers(),
        json_payload=_payload(),
        capability_id=CAPABILITY,
    )


def _policy(*, inference=True, health=True):
    grants = []
    if inference:
        grants.append(_grant(facts=_inference_facts(), caller=CALLER, purpose=PURPOSE, data=DATA))
    if health:
        facts = disclosure_facts(
            transport=TransportClass.HTTP,
            method="GET",
            url=HEALTH,
            headers={"Authorization": f"Bearer {SECRET}"},
            capability_id=None,
        )
        grants.append(_grant(
            facts=facts, caller="settings_provider_health.openai", purpose="provider_health_verification",
            data=frozenset({DataCategory.STRUCTURAL_METADATA}),
        ))
    return DisclosurePolicy(version=VERSION, grants=tuple(grants))


def _send_fixture(mediator, *, payload, headers, initiation, url=INFERENCE, method="POST"):
    # Transport facts are deliberately value-free. Validate the exact synthetic
    # values at the caller, then pass the same detached snapshot to the mediator.
    serialized = json.dumps(payload, sort_keys=True, allow_nan=False)
    snapshot = json.loads(serialized)
    request_headers = dict(headers)
    allowed_values = (
        serialized == json.dumps(_payload(), sort_keys=True)
        and request_headers == _headers()
        and url == INFERENCE
    )

    def classify(facts):
        if not allowed_values or facts != _inference_facts():
            return None
        return HttpDisclosureContext(
            caller=CALLER,
            purpose=PURPOSE,
            provider="openai",
            provider_class=ProviderClass.HOSTED_MODEL,
            data_categories=DATA,
            credential_categories=CREDENTIALS,
            initiation=initiation,
        )

    return mediator.request(
        CAPABILITY,
        method,
        url,
        json_payload=snapshot,
        headers=request_headers,
        disclosure_classifier=classify,
        follow_redirects=False,
        request_id="synthetic-conversation-proof",
    )


@pytest.fixture
def boundary(monkeypatch, tmp_path):
    evidence = tmp_path / "disclosure.jsonl"
    ledger = LedgerWriter(tmp_path / "audit.jsonl")
    sink = JsonlDisclosureEvidenceSink(VerifiedLocalEvidenceTarget(evidence, locality_verified=True))
    attempts = []

    def dns(*args, **kwargs):
        attempts.append("dns")
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]

    def open_session():
        attempts.append("session")
        return SimpleNamespace(request=send)

    def send(**kwargs):
        attempts.append("send")
        assert kwargs["url"] in {INFERENCE, HEALTH}
        assert kwargs["allow_redirects"] is False
        prior = json.loads(evidence.read_text(encoding="utf-8").splitlines()[-1])
        assert prior["decision"] == "allow"
        assert prior["purpose"] == (PURPOSE if kwargs["url"] == INFERENCE else "provider_health_verification")
        if kwargs["url"] == INFERENCE:
            assert kwargs["method"] == "POST" and kwargs["json"] == _payload()
            assert kwargs["headers"] == _headers()
        else:
            assert kwargs["method"] == "GET" and kwargs["headers"] == {"Authorization": f"Bearer {SECRET}"}
        return SimpleNamespace(
            status_code=200,
            content=b"{}",
            text="{}",
            is_redirect=False,
            is_permanent_redirect=False,
            raise_for_status=lambda: None,
            json=lambda: {"output_text": "Tuesday."},
        )

    def make(policy, evidence_sink=sink):
        mediator = NetworkMediator(disclosure_policy=policy, disclosure_evidence_sink=evidence_sink)
        mediator.ledger = ledger
        return mediator

    monkeypatch.setattr("src.governor.network_mediator.socket.getaddrinfo", dns)
    monkeypatch.setattr("src.governor.network_mediator.requests.Session", open_session)
    monkeypatch.delenv("SSLKEYLOGFILE", raising=False)
    return SimpleNamespace(make=make, attempts=attempts, evidence=evidence, ledger=ledger)


def _send(mediator, **overrides):
    return _send_fixture(mediator, **{
        "payload": _payload(),
        "headers": _headers(),
        "initiation": InitiationClass.USER_INITIATED,
        **overrides,
    })


def test_explicit_inference_and_connection_test_have_separate_durable_receipts(boundary):
    mediator = boundary.make(_policy())

    assert _send(mediator)["data"] == {"output_text": "Tuesday."}
    assert _health_check("openai", SECRET, mediator)[0] is True
    assert boundary.attempts.count("send") == 2

    receipt_text = boundary.evidence.read_text(encoding="utf-8")
    ledger_text = boundary.ledger.path.read_text(encoding="utf-8")
    rows = [json.loads(line) for line in receipt_text.splitlines()]
    assert [(row["purpose"], row["decision"]) for row in rows] == [
        (PURPOSE, "allow"), ("provider_health_verification", "allow")
    ]
    assert set(rows[0]["credential_categories"]) == {"bearer_token", "origin_credential"}
    assert rows[1]["credential_categories"] == ["bearer_token"]
    assert all(value not in receipt_text + ledger_text for value in (SECRET, PROMPT, CONTEXT))


@pytest.mark.parametrize("case", [
    "denied", "unknown", "other_provider", "other_route", "method", "extra_field",
    "prompt", "context", "model", "output_limit", "retention", "background",
    "credential", "missing_evidence", "failed_evidence", "health_only", "wrong_shape_grant",
    "wrong_provider_grant", "wrong_route_grant",
])
def test_rejections_never_reach_dns_or_transport(boundary, case):
    policy = _policy()
    payload = _payload()
    params = {"payload": payload}
    sink_override = {}
    if case == "denied":
        policy = _policy(inference=False, health=False)
    elif case == "unknown":
        policy = None
    elif case == "other_provider":
        params["url"] = "https://example.test/v1/responses"
    elif case == "other_route":
        params["url"] = "https://api.openai.com/v1/chat/completions"
    elif case == "method":
        params["method"] = "GET"
    elif case == "extra_field":
        payload["tools"] = []
    elif case == "prompt":
        payload["input"][1]["content"][0]["text"] = "Unexpected synthetic prompt."
    elif case == "context":
        payload["input"][0]["content"][0]["text"] = "Unexpected synthetic context."
    elif case == "model":
        payload["model"] = "another-synthetic-model"
    elif case == "output_limit":
        payload["max_output_tokens"] = 65
    elif case == "retention":
        payload["store"] = True
    elif case == "background":
        params["initiation"] = InitiationClass.AUTOMATIC
    elif case == "credential":
        params["headers"] = {**_headers(), "Authorization": "Bearer unrelated-synthetic-token"}
    elif case == "missing_evidence":
        sink_override["evidence_sink"] = None
    elif case == "failed_evidence":
        def refuse(_record):
            raise OSError("synthetic receipt write failure")
        sink_override["evidence_sink"] = SimpleNamespace(append=refuse)
    elif case == "health_only":
        policy = _policy(inference=False)
    elif case == "wrong_shape_grant":
        policy = replace(policy, grants=(replace(policy.grants[0], request_shapes=frozenset({frozenset()})),))

    elif case == "wrong_provider_grant":
        policy = replace(policy, grants=(replace(policy.grants[0], provider="other-provider"),))
    elif case == "wrong_route_grant":
        policy = replace(policy, grants=(replace(policy.grants[0], effective_routes=frozenset({"proxy"})),))

    with pytest.raises(DisclosureDeniedError):
        _send(boundary.make(policy, **sink_override), **params)
    assert boundary.attempts == []
    assert not boundary.ledger.path.exists()
    if boundary.evidence.exists():
        receipt = boundary.evidence.read_text(encoding="utf-8")
        assert all(value not in receipt for value in (SECRET, PROMPT, CONTEXT))


def test_inference_grant_cannot_authorize_connection_test(boundary):
    ok, detail = _health_check("openai", SECRET, boundary.make(_policy(health=False)))
    assert ok is None and "Data-Out policy" in detail
    assert boundary.attempts == []

def test_request_without_trusted_caller_context_is_unknown(boundary):
    mediator = boundary.make(_policy())
    with pytest.raises(DisclosureDeniedError):
        mediator.request(CAPABILITY, "POST", INFERENCE, json_payload=_payload(), headers=_headers())
    assert boundary.attempts == []
    receipt = json.loads(boundary.evidence.read_text(encoding="utf-8"))
    assert receipt["decision"] == "unknown"
    assert receipt["transport_observed"] is False
