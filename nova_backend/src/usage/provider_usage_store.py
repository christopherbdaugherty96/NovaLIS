from __future__ import annotations

import ctypes
import hashlib
import json
import os
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from src.durability.corruption import StateCorruptError, read_json_state, require_state
from src.durability.maintenance import (
    ControlLockActiveError,
    authoritative_mutation,
    exclusive_control_lock,
    maintenance_lock_path,
    mutation_scope,
)
from src.utils.persistent_state import runtime_path, shared_path_lock, write_json_atomic


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _utc_day() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _estimate_tokens(text: str) -> int:
    raw = str(text or "").strip()
    if not raw:
        return 0
    return max(1, round(len(raw) / 4))


class PilotBudgetError(RuntimeError):
    """A hosted attempt could not be safely accounted for."""


def _pilot_digest(pilot: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(pilot, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _durable_json(path: Path, value: dict[str, Any]) -> None:
    temporary = path.with_name(f"{path.name}.{uuid4().hex}.tmp")
    try:
        with temporary.open("x", encoding="utf-8") as stream:
            json.dump(value, stream, sort_keys=True)
            stream.flush()
            os.fsync(stream.fileno())
        if os.name == "nt":
            move = ctypes.WinDLL("kernel32", use_last_error=True).MoveFileExW
            move.argtypes = (ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint32)
            move.restype = ctypes.c_int
            replace_existing, write_through = 0x1, 0x8
            if not move(str(temporary), str(path), replace_existing | write_through):
                raise ctypes.WinError(ctypes.get_last_error())
        else:
            os.replace(temporary, path)
            descriptor = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
    finally:
        temporary.unlink(missing_ok=True)


class ProviderUsageStore:
    """Tracks governed provider-usage awareness without pretending to know exact billing."""

    SCHEMA_VERSION = "1.1"
    DEFAULT_DAILY_TOKEN_BUDGET = 12000
    DEFAULT_WARNING_RATIO = 0.8
    MAX_PILOT_ATTEMPTS = 2

    def __init__(
        self,
        path: str | Path | None = None,
        *,
        daily_token_budget: int | None = None,
        warning_ratio: float | None = None,
        pilot_container: Path | None = None,
    ) -> None:
        default_path = (
            runtime_path(__file__, "data", "nova_state", "usage", "provider_usage.json")
        )
        self._path = Path(path) if path else default_path
        self._lock = shared_path_lock(self._path)
        self._pilot_checkpoint = self._path.with_suffix(".pilot-checkpoint.json")
        self._pilot_control = (
            maintenance_lock_path(container_root=pilot_container).parent
            if path is None or pilot_container is not None else None
        )
        self._pilot_authority: tuple[int, str] | None = None
        self._write_lock_path = self._path.with_suffix(".write.lock")
        self._daily_budget = int(daily_token_budget or self.DEFAULT_DAILY_TOKEN_BUDGET)
        self._warning_ratio = float(warning_ratio or self.DEFAULT_WARNING_RATIO)
        if not self._path.exists() and not self._pilot_checkpoint.exists():
            with mutation_scope(), self._write_lock():
                if not self._path.exists() and not self._pilot_checkpoint.exists():
                    self._path.parent.mkdir(parents=True, exist_ok=True)
                    self._write_state(self._default_state())

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            state = self._read_state()
            if str(state.get("current_day") or "") == _utc_day():
                return self._build_snapshot(state)
        with mutation_scope(), self._write_lock():
            state = self._read_state()
            if self._roll_day_if_needed(state):
                self._write_state(state)
            return self._build_snapshot(state)

    @authoritative_mutation
    def configure_budget(
        self,
        *,
        daily_token_budget: int | None = None,
        warning_ratio: float | None = None,
    ) -> dict[str, Any]:
        enrolled = self._pilot_control is not None and (self._pilot_control / "provider-pilot").exists()
        lock = self._pilot_lock() if enrolled else self._write_lock()
        with lock as evidence:
            if daily_token_budget is not None:
                self._daily_budget = max(1, int(daily_token_budget))
            if warning_ratio is not None:
                ratio = float(warning_ratio)
                self._warning_ratio = min(0.95, max(0.1, ratio))
            state = self._verified_pilot(evidence)[0] if evidence is not None else self._read_state()
            state["updated_at"] = _utc_now()
            self._write_state(state)
            return self._build_snapshot(state)

    @authoritative_mutation
    def record_reasoning_event(
        self,
        *,
        provider: str,
        route: str,
        analysis_profile: str,
        prompt_text: str,
        response_text: str,
        model_label: str = "",
        request_id: str = "",
        exact_usage_available: bool = False,
        exact_input_tokens: int | None = None,
        exact_output_tokens: int | None = None,
        exact_total_tokens: int | None = None,
        estimated_cost_usd: float | None = None,
    ) -> dict[str, Any]:
        with self._write_lock():
            state = self._read_state()
            self._roll_day_if_needed(state)
            daily = dict(state.get("daily") or {})
            input_tokens = _estimate_tokens(prompt_text)
            output_tokens = _estimate_tokens(response_text)
            total_tokens = input_tokens + output_tokens
            exact_input = max(0, int(exact_input_tokens or 0))
            exact_output = max(0, int(exact_output_tokens or 0))
            exact_total = max(0, int(exact_total_tokens or 0))
            if exact_total <= 0 and (exact_input > 0 or exact_output > 0):
                exact_total = exact_input + exact_output
            exact_usage_measured = bool(exact_usage_available or exact_total > 0)
            cost_value = max(0.0, float(estimated_cost_usd or 0.0))

            daily["event_count"] = int(daily.get("event_count") or 0) + 1
            daily["estimated_input_tokens"] = int(daily.get("estimated_input_tokens") or 0) + input_tokens
            daily["estimated_output_tokens"] = int(daily.get("estimated_output_tokens") or 0) + output_tokens
            daily["estimated_total_tokens"] = int(daily.get("estimated_total_tokens") or 0) + total_tokens
            if exact_usage_measured:
                daily["exact_input_tokens"] = int(daily.get("exact_input_tokens") or 0) + exact_input
                daily["exact_output_tokens"] = int(daily.get("exact_output_tokens") or 0) + exact_output
                daily["exact_total_tokens"] = int(daily.get("exact_total_tokens") or 0) + exact_total
            if cost_value > 0:
                daily["estimated_cost_usd"] = round(float(daily.get("estimated_cost_usd") or 0.0) + cost_value, 6)
            daily["last_event_at"] = _utc_now()
            state["daily"] = daily

            events = list(state.get("recent_events") or [])
            events.insert(
                0,
                {
                    "timestamp": _utc_now(),
                    "provider": str(provider or "").strip() or "Unknown provider",
                    "route": str(route or "").strip() or "Unknown route",
                    "analysis_profile": str(analysis_profile or "").strip() or "analysis",
                    "model_label": str(model_label or "").strip(),
                    "request_id": str(request_id or "").strip(),
                    "estimated_input_tokens": input_tokens,
                    "estimated_output_tokens": output_tokens,
                    "estimated_total_tokens": total_tokens,
                    "exact_input_tokens": exact_input if exact_usage_measured else 0,
                    "exact_output_tokens": exact_output if exact_usage_measured else 0,
                    "exact_total_tokens": exact_total if exact_usage_measured else 0,
                    "estimated_cost_usd": cost_value,
                    "usage_measurement": "exact" if exact_usage_measured else "estimated",
                },
            )
            state["recent_events"] = events[:20]
            state["updated_at"] = _utc_now()
            self._write_state(state)
            return self._build_snapshot(state)

    @contextmanager
    def _write_lock(self):
        with self._lock:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            try:
                with exclusive_control_lock(self._write_lock_path):
                    yield
            except ControlLockActiveError:
                raise PilotBudgetError("Provider usage store is busy.") from None

    @contextmanager
    def _pilot_lock(self):
        if self._pilot_control is None:
            raise PilotBudgetError("Pilot accounting requires a stable control plane.")
        try:
            with (
                mutation_scope(container_root=self._pilot_control.parent),
                exclusive_control_lock(self._pilot_control / "provider-pilot.lock"),
                self._write_lock(),
            ):
                yield self._pilot_control / "provider-pilot" / "accounting.json"
        except ControlLockActiveError:
            raise PilotBudgetError("Pilot accounting is busy.") from None

    @authoritative_mutation
    def initialize_pilot(
        self,
        *,
        ceiling_nanos: int,
        model: str,
        context_token_bound: int,
        output_token_bound: int,
        input_nanos_per_token: int,
        output_nanos_per_token: int,
    ) -> None:
        """Install an explicitly authorized, text-only pilot pricing contract.

        Bounds must come from a verified provider/model contract before any live
        activation. No production UI or startup path initializes a pilot.
        """
        values = (ceiling_nanos, context_token_bound, output_token_bound,
                  input_nanos_per_token, output_nanos_per_token)
        if any(type(value) is not int or value <= 0 for value in values) or not model.strip():
            raise PilotBudgetError("Invalid pilot ceiling or pricing contract.")
        with self._pilot_lock() as evidence:
            state = self._read_pilot_state()
            if evidence.parent.exists() or self._pilot_checkpoint.exists() or "pilot" in state:
                raise PilotBudgetError("Existing pilot accounting cannot be reset.")
            pilot = {
                "ceiling": ceiling_nanos, "model": model,
                "input_bound": context_token_bound, "output_bound": output_token_bound,
                "input_price": input_nanos_per_token, "output_price": output_nanos_per_token,
                "attempts": {}, "blocked": False,
            }
            # The directory also records enrollment if the witness file disappears.
            # A partial initialization requires reconciliation, never a fresh ceiling.
            evidence.parent.mkdir()
            generation = uuid4().hex
            self._write_pilot(state, pilot, evidence, generation=generation)
            self._pilot_authority = (os.getpid(), generation)

    @authoritative_mutation
    def reauthorize_pilot(self) -> None:
        """Explicitly renew local authority against reconciled, unchanged accounting."""
        with self._pilot_lock() as evidence:
            _, pilot, _ = self._verified_pilot(evidence)
            if pilot["blocked"]:
                raise PilotBudgetError("Pilot accounting is blocked.")
            generation = uuid4().hex
            self._write_pilot_evidence(evidence, pilot, generation)
            try:
                evidence.with_name("authorization-revoked.json").unlink(missing_ok=True)
            except OSError:
                raise PilotBudgetError("Pilot authorization remains revoked.") from None
            self._pilot_authority = (os.getpid(), generation)

    def _read_pilot_state(self) -> dict[str, Any]:
        try:
            return self._read_state()
        except (OSError, StateCorruptError):
            raise PilotBudgetError("Pilot accounting is unavailable or out of date.") from None

    def _revoke_pilot_authority(self, evidence: Path) -> None:
        had_authority = self._pilot_authority is not None
        self._pilot_authority = None
        if had_authority or evidence.parent.exists():
            try:
                evidence.parent.mkdir(exist_ok=True)
                _durable_json(evidence.with_name("authorization-revoked.json"), {"revoked": True})
            except OSError:
                raise PilotBudgetError("Pilot authorization revocation could not be persisted.") from None

    def _verified_pilot(self, evidence: Path) -> tuple[dict[str, Any], dict[str, Any], str]:
        try:
            state = self._read_pilot_state()
            pilot = state["pilot"]
            checkpoint = json.loads(self._pilot_checkpoint.read_text(encoding="utf-8"))
            witness = json.loads(evidence.read_text(encoding="utf-8"))
            generation = witness["authorization_generation"]
            if (
                checkpoint != {"digest": _pilot_digest(pilot)}
                or witness["pilot"] != pilot
                or not isinstance(generation, str)
                or not generation
            ):
                raise ValueError
            return state, pilot, generation
        except (PilotBudgetError, OSError, KeyError, TypeError, ValueError):
            self._revoke_pilot_authority(evidence)
            raise PilotBudgetError("Pilot accounting requires reconciliation.") from None

    @staticmethod
    def _write_pilot_evidence(evidence: Path, pilot: dict[str, Any], generation: str) -> None:
        try:
            _durable_json(evidence, {"pilot": pilot, "authorization_generation": generation})
        except OSError:
            raise PilotBudgetError("Stable pilot evidence could not be persisted.") from None

    def _write_pilot(
        self, state: dict[str, Any], pilot: dict[str, Any], evidence: Path, *, generation: str,
    ) -> None:
        # Update the non-restored evidence first. A partial commit leaves a
        # mismatch and preserves the reservation or settlement for reconciliation.
        try:
            self._write_pilot_evidence(evidence, pilot, generation)
            _durable_json(self._pilot_checkpoint, {"digest": _pilot_digest(pilot)})
            _durable_json(self._path, {**state, "pilot": pilot})
        except (OSError, PilotBudgetError):
            self._revoke_pilot_authority(evidence)
            raise PilotBudgetError("Pilot accounting could not be persisted.") from None

    @authoritative_mutation
    def suspend_pilot(self) -> None:
        """Revoke spending authority while preserving accounting for settlement."""
        with self._pilot_lock() as evidence:
            self._revoke_pilot_authority(evidence)

    @authoritative_mutation
    def reserve_pilot_attempt(
        self, attempt_id: str, *, model: str, max_output_tokens: int,
        expected_terms: dict[str, int] | None = None,
        require_settled_attempts: bool = False,
    ) -> None:
        if not attempt_id.strip():
            raise PilotBudgetError("A durable attempt ID is required.")
        with self._pilot_lock() as evidence:
            pilot_state, pilot, generation = self._verified_pilot(evidence)
            if (
                self._pilot_authority != (os.getpid(), generation)
                or evidence.with_name("authorization-revoked.json").exists()
            ):
                raise PilotBudgetError("Pilot authorization must be renewed.")
            if pilot["blocked"] or model != pilot["model"]:
                raise PilotBudgetError("Pilot model or accounting is blocked.")
            if expected_terms is not None and any(
                pilot.get(field) != value for field, value in expected_terms.items()
            ):
                raise PilotBudgetError("Pilot accounting does not match the requested contract.")
            if type(max_output_tokens) is not int or not 0 < max_output_tokens <= pilot["output_bound"]:
                raise PilotBudgetError("Requested output exceeds the pilot contract.")
            attempts = pilot["attempts"]
            if attempt_id in attempts:
                raise PilotBudgetError("This pilot attempt ID has already been used.")
            if require_settled_attempts and any("settled" not in item for item in attempts.values()):
                raise PilotBudgetError("A previous pilot reservation is unresolved.")
            # Every durable reservation consumes a slot, including an uncertain
            # send or a later zero-cost settlement. Renewing authority never deletes attempts.
            if len(attempts) >= self.MAX_PILOT_ATTEMPTS:
                raise PilotBudgetError("The pilot's two-attempt limit has been reached.")
            reserve = pilot["input_bound"] * pilot["input_price"] + max_output_tokens * pilot["output_price"]
            committed = sum(item.get("settled", item["reserved"]) for item in attempts.values())
            if committed + reserve > pilot["ceiling"]:
                raise PilotBudgetError("Request would exceed the cumulative pilot ceiling.")
            attempts[attempt_id] = {
                "reserved": reserve, "input_bound": pilot["input_bound"], "output_bound": max_output_tokens,
                "input_price": pilot["input_price"], "output_price": pilot["output_price"],
            }
            self._write_pilot(pilot_state, pilot, evidence, generation=generation)

    @authoritative_mutation
    def settle_pilot_attempt(self, attempt_id: str, *, input_tokens: int, output_tokens: int) -> int:
        if any(type(value) is not int or value < 0 for value in (input_tokens, output_tokens)):
            raise PilotBudgetError("Provider usage is unavailable or invalid.")
        with self._pilot_lock() as evidence:
            state, pilot, generation = self._verified_pilot(evidence)
            attempt = pilot["attempts"].get(attempt_id)
            if attempt is None:
                raise PilotBudgetError("Unknown pilot attempt.")
            counts = [input_tokens, output_tokens]
            cost = input_tokens * attempt["input_price"] + output_tokens * attempt["output_price"]
            if "settled" in attempt:
                if attempt["usage"] != counts:
                    raise PilotBudgetError("Conflicting settlement for this attempt.")
                return attempt["settled"]
            attempt.update(settled=cost, usage=counts)
            violated = (
                cost > attempt["reserved"]
                or input_tokens > attempt["input_bound"]
                or output_tokens > attempt["output_bound"]
            )
            pilot["blocked"] = pilot["blocked"] or violated
            self._write_pilot(state, pilot, evidence, generation=generation)
            if violated:
                raise PilotBudgetError("Provider usage exceeded the reserved cost bound.")
            return cost

    def _build_snapshot(self, state: dict[str, Any]) -> dict[str, Any]:
        daily = dict(state.get("daily") or {})
        used = int(daily.get("estimated_total_tokens") or 0)
        exact_total = int(daily.get("exact_total_tokens") or 0)
        event_count = int(daily.get("event_count") or 0)
        estimated_cost_usd = round(float(daily.get("estimated_cost_usd") or 0.0), 6)
        warning_threshold = int(round(self._daily_budget * self._warning_ratio))
        remaining = max(0, self._daily_budget - used)

        if used >= self._daily_budget:
            budget_state = "limit"
            budget_state_label = "Budget reached"
        elif used >= warning_threshold:
            budget_state = "warning"
            budget_state_label = "Budget low"
        else:
            budget_state = "normal"
            budget_state_label = "Normal"

        if event_count == 0:
            summary = (
                "No governed provider usage recorded today. "
                "Nova stays local-first unless you explicitly enable a metered path later."
            )
        else:
            summary = (
                f"{event_count} governed reasoning call"
                f"{'s' if event_count != 1 else ''} today, about {used:,} estimated tokens total. "
                f"Budget state: {budget_state_label}."
            )
            if estimated_cost_usd > 0:
                summary = f"{summary} Estimated cost so far: ${estimated_cost_usd:.4f}."

        cost_tracking_label = (
            "Estimated cost visibility is live for supported providers"
            if estimated_cost_usd > 0
            else "Exact cost tracking is not live yet"
        )

        return {
            "schema_version": self.SCHEMA_VERSION,
            "current_day": str(state.get("current_day") or _utc_day()),
            "summary": summary,
            "event_count": event_count,
            "estimated_input_tokens": int(daily.get("estimated_input_tokens") or 0),
            "estimated_output_tokens": int(daily.get("estimated_output_tokens") or 0),
            "estimated_total_tokens": used,
            "exact_input_tokens": int(daily.get("exact_input_tokens") or 0),
            "exact_output_tokens": int(daily.get("exact_output_tokens") or 0),
            "exact_total_tokens": exact_total,
            "estimated_cost_usd": estimated_cost_usd,
            "measurement_label": "Estimated tokens",
            "cost_tracking_label": cost_tracking_label,
            "budget_tokens": self._daily_budget,
            "warning_threshold_tokens": warning_threshold,
            "budget_remaining_tokens": remaining,
            "budget_state": budget_state,
            "budget_state_label": budget_state_label,
            "last_event_at": str(daily.get("last_event_at") or ""),
            "recent_events": list(state.get("recent_events") or [])[:8],
            "updated_at": str(state.get("updated_at") or ""),
        }

    def _default_state(self) -> dict[str, Any]:
        return {
            "schema_version": self.SCHEMA_VERSION,
            "current_day": _utc_day(),
            "daily": {
                "event_count": 0,
                "estimated_input_tokens": 0,
                "estimated_output_tokens": 0,
                "estimated_total_tokens": 0,
                "exact_input_tokens": 0,
                "exact_output_tokens": 0,
                "exact_total_tokens": 0,
                "estimated_cost_usd": 0.0,
                "last_event_at": "",
            },
            "recent_events": [],
            "updated_at": _utc_now(),
        }

    def _roll_day_if_needed(self, state: dict[str, Any]) -> bool:
        current_day = _utc_day()
        if str(state.get("current_day") or "") == current_day:
            return False
        state["current_day"] = current_day
        state["daily"] = {
            "event_count": 0,
            "estimated_input_tokens": 0,
            "estimated_output_tokens": 0,
            "estimated_total_tokens": 0,
            "exact_input_tokens": 0,
            "exact_output_tokens": 0,
            "exact_total_tokens": 0,
            "estimated_cost_usd": 0.0,
            "last_event_at": "",
        }
        state["updated_at"] = _utc_now()
        return True

    def _read_state(self) -> dict[str, Any]:
        if not self._path.exists():
            require_state(
                not self._pilot_checkpoint.exists(), "provider_usage", self._path,
                "usage state is missing for an active pilot",
            )
            return self._default_state()
        state = read_json_state(self._path, "provider_usage")
        require_state(isinstance(state, dict), "provider_usage", self._path, "expected object")
        require_state(isinstance(state.get("daily", {}), dict), "provider_usage", self._path, "daily must be an object")
        require_state(isinstance(state.get("recent_events", []), list), "provider_usage", self._path, "recent_events must be a list")
        require_state(all(isinstance(item, dict) for item in state["recent_events"]), "provider_usage", self._path, "recent event records must be objects")
        state.setdefault("schema_version", self.SCHEMA_VERSION)
        state.setdefault("current_day", _utc_day())
        state.setdefault("daily", {})
        state.setdefault("recent_events", [])
        state.setdefault("updated_at", _utc_now())
        return state

    def _write_state(self, state: dict[str, Any]) -> None:
        if "pilot" in state:
            _durable_json(self._path, state)
        else:
            write_json_atomic(self._path, state)


provider_usage_store = ProviderUsageStore()
