from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from src.trust.session_activity import ActivityOrigin, render_activity_item
from src.websocket.execution_receipts import ExecutionReceipt

LOCAL_CONVERSATION_SUMMARY_RE = re.compile(
    r"^\s*(?:(?:can|could|would)\s+you\s+)?(?:summari[sz]e|recap|sum\s+up)\s+"
    r"(?:our\s+(?:discussion|conversation)(?:\s+so\s+far)?"
    r"|(?:everything|what)\s+we\s+(?:just\s+)?discussed)\s*[?!.]*\s*$",
    re.IGNORECASE,
)

RECAP_TURN_LIMIT = 8
PROTECTED_EXCERPT = "[Credential-bearing excerpt omitted.]"
_CREDENTIAL_CUE_RE = re.compile(
    r"\b(?:api[ _-]?key|access[ _-]?token|refresh[ _-]?token|client[ _-]?secret|"
    r"password|authorization\s*:\s*bearer|private\s+key)\b"
    r"|\b(?:sk-(?:proj-)?|gh[pousr]_|github_pat_)[A-Za-z0-9_-]{12,}",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class RecapExchange:
    request: str
    responses: tuple[str, ...]
    evidence_ids: tuple[str, ...]
    decision: str | None = None
    unresolved: bool = False
    reminder_receipt: ExecutionReceipt | None = None


def recap_excerpt(value: Any, *, limit: int = 220) -> str:
    clean = re.sub(r"\s+", " ", str(value or "")).strip()
    if _CREDENTIAL_CUE_RE.search(clean):
        return PROTECTED_EXCERPT
    return clean if len(clean) <= limit else clean[:limit - 1].rstrip() + "…"


def _news_evidence_lines(active_news_evidence: Any) -> list[str]:
    if not isinstance(active_news_evidence, Mapping):
        return []
    query = recap_excerpt(active_news_evidence.get("query"))
    if not query:
        return []
    results = active_news_evidence.get("results")
    available_results = results if isinstance(results, list) else []
    if active_news_evidence.get("status") != "available" or not available_results:
        return [
            f'- Retrieval failed for "{query}"; no current sources were retrieved.',
            "- Current developments and source agreement remain unverified.",
        ]

    source_labels: list[str] = []
    for raw in available_results[:5]:
        if not isinstance(raw, Mapping):
            continue
        source = recap_excerpt(raw.get("source"), limit=100)
        title = recap_excerpt(raw.get("title"), limit=160)
        label = ": ".join(part for part in (source, title) if part)
        if label:
            source_labels.append(label)
    lines = [f'- Governed retrieval for "{query}" returned {len(available_results)} result(s).']
    lines.extend(f"  - Retrieved evidence: {label}" for label in source_labels)
    lines.append("- Retrieval records what Nova obtained; it does not independently prove each source claim.")
    return lines


def render_local_conversation_summary(
    *,
    exchanges: Iterable[RecapExchange],
    activity_items: Iterable[Mapping[str, Any]] = (),
    active_news_evidence: Any = None,
    pending_labels: Iterable[str] = (),
    history_truncated: bool = False,
) -> str:
    """Summarize foreground exchanges and their correlated action evidence."""
    turns = list(exchanges)
    pending = list(pending_labels)
    if not turns and not pending:
        return (
            "I do not have enough prior conversation in the history currently available to summarize. "
            "No external search was performed."
        )

    lines = ["Summary of the conversation history currently available to me:"]
    if turns:
        lines.append("What we discussed and what Nova reported:")
        for turn in turns:
            lines.append(f'- "{turn.request}"')
            lines.extend(f"  - Nova reported: {response}" for response in turn.responses)

    decisions = [turn.decision for turn in turns if turn.decision]
    if decisions:
        lines.append("Explicit decisions:")
        lines.extend(f"- {decision}" for decision in decisions)

    evidence_ids = {receipt_id for turn in turns for receipt_id in turn.evidence_ids}
    outcomes = [
        item for item in activity_items
        if item.get("stable_id") in evidence_ids and item.get("activity_origin") == ActivityOrigin.USER_ACTION.value
    ]
    reminders = [turn.reminder_receipt for turn in turns if turn.reminder_receipt is not None]
    if outcomes or reminders:
        lines.append("Action evidence:")
        lines.extend(recap_excerpt(render_activity_item(item), limit=500)
                     for item in outcomes[-RECAP_TURN_LIMIT:])
        lines.extend(
            f"- Local reminder creation verified ({receipt.id}). Delivery was not verified."
            for receipt in reminders
        )

    evidence_lines = _news_evidence_lines(active_news_evidence)
    if evidence_lines:
        lines.append("News evidence status:")
        lines.extend(evidence_lines)
    if pending:
        lines.append("Still pending:")
        lines.extend(f"- {item}" for item in pending)
    unresolved = [turn.request for turn in turns if turn.unresolved]
    if unresolved:
        lines.append("Requests without a confirmed result in this recap:")
        lines.extend(f'- "{request}"' for request in unresolved)

    lines.append("Reported answers are not independently verified. Action outcomes come from correlated session receipts and recorded non-execution facts.")
    lines.append(
        "Earlier turns were omitted because the recap window is full." if history_truncated
        else "This recap covers only the bounded history available in this session. Excerpts may be shortened."
    )
    return "\n".join(lines)
