"""Offline and VM power-loss proof for the isolated hosted-pilot accounting store.

Only a synthetic credential and Nova's offline mocked transport are loaded.
Azure mode requires an already provisioned, owner-approved disposable VM with
SSH and this repo installed. No live provider request is made.
The controller keeps evidence on the controller machine, outside the guest disk.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib
import ipaddress
import json
import queue
import re
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "nova_backend"))

usage_module = importlib.import_module("src.usage.provider_usage_store")
from src.connections.connections_store import ConnectionsStore  # noqa: E402
from src.governor.disclosure_policy import (  # noqa: E402
    JsonlDisclosureEvidenceSink,
    VerifiedLocalEvidenceTarget,
)
from src.ledger.writer import LedgerWriter  # noqa: E402
from src.providers.synthetic_hosted_pilot import (  # noqa: E402
    PROPOSED_MODEL,
    SYNTHETIC_KEY,
    prepare_proposed_pilot,
)
from tests.phase45._synthetic_credential_protector import SyntheticCredentialProtector  # noqa: E402

MODEL = PROPOSED_MODEL
SESSION_ID = "power-loss-session"
TURN_ID = "power-loss-turn"
ATTEMPT = hashlib.sha256(f"{SESSION_ID}:{TURN_ID}".encode()).hexdigest()
FILES = ("evidence", "checkpoint", "state")
PHASES = tuple(f"{side}:{name}" for name in FILES for side in ("before", "after"))


def durable_external_record(path: Path, value: dict) -> None:
    usage_module._durable_json(path, value)


def paths(root: Path) -> dict[str, Path]:
    state = root / "usage" / "provider_usage.json"
    return {
        "state": state,
        "checkpoint": state.with_suffix(".pilot-checkpoint.json"),
        "evidence": root / "control" / "provider-pilot" / "accounting.json",
    }


def store(root: Path) -> usage_module.ProviderUsageStore:
    return usage_module.ProviderUsageStore(paths(root)["state"], pilot_container=root)


def initialize(root: Path) -> usage_module.ProviderUsageStore:
    account = store(root)
    account.initialize_pilot(
        ceiling_nanos=610_000_000, model=MODEL, context_token_bound=400_000,
        output_token_bound=64, input_nanos_per_token=750, output_nanos_per_token=4_500,
    )
    return account


def worker(root: Path, stage: str, phase: str) -> None:
    if root.exists():
        raise RuntimeError("Proof root must be fresh; never overwrite a prior crash disk")
    root.mkdir(parents=True)
    account = initialize(root)
    credentials = ConnectionsStore(
        root / "credentials.json", protector=SyntheticCredentialProtector(),
        inject_environment=False,
    )
    credentials.save_key("openai", SYNTHETIC_KEY)
    sink = JsonlDisclosureEvidenceSink(
        VerifiedLocalEvidenceTarget(root / "disclosure.jsonl", locality_verified=True),
    )

    def mocked_transport(**kwargs):
        # This is the real offline mediator's transport callback, after Nova's
        # reservation and disclosure checks. The controller witnesses it outside
        # the guest before any settlement power cut.
        current = json.loads(paths(root)["state"].read_text(encoding="utf-8"))["pilot"]
        witness = json.loads(paths(root)["evidence"].read_text(encoding="utf-8"))["pilot"]
        if ATTEMPT not in current["attempts"] or witness != current:
            raise AssertionError("Mocked send reached transport without durable reservation")
        disclosure = json.loads((root / "disclosure.jsonl").read_text(encoding="utf-8").splitlines()[-1])
        if disclosure.get("decision") != "allow":
            raise AssertionError("Mocked send reached transport without allowed disclosure evidence")
        if kwargs["json"]["model"] != MODEL or kwargs["allow_redirects"] is not False:
            raise AssertionError("Mocked transport received an altered pilot request")
        print(json.dumps({"mock_send": ATTEMPT, "route": "offline_provider_transport"}), flush=True)
        data = {
            "model": MODEL, "service_tier": "default", "status": "completed",
            "error": None, "incomplete_details": None,
            "output_text": "Synthetic advisory reply.",
            "usage": {"input_tokens": 3, "output_tokens": 2, "total_tokens": 5},
        }
        return SimpleNamespace(
            status_code=200, content=b"{}", text="{}", is_redirect=False,
            is_permanent_redirect=False, raise_for_status=lambda: None,
            json=lambda: data,
        )

    pilot = prepare_proposed_pilot(
        enabled=True, credentials=credentials, usage=account, evidence_sink=sink,
        mock_session_factory=lambda: SimpleNamespace(request=mocked_transport),
        mock_resolve_host=lambda *_: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))],
    )
    if pilot is None:
        raise AssertionError("Offline pilot was not composed")
    pilot._mediator.ledger = LedgerWriter(root / "network.jsonl")
    targets = {path.resolve(): name for name, path in paths(root).items()}
    original = usage_module._durable_json

    write_count = {name: 0 for name in FILES}

    def paused_write(path: Path, value: dict) -> None:
        name = targets.get(Path(path).resolve())
        if name is not None:
            write_count[name] += 1
        selected = name is not None and write_count[name] == (2 if stage == "settle" else 1)
        if selected and phase == f"before:{name}":
            print(json.dumps({"phase": phase, "stage": stage, "root": str(root)}), flush=True)
            while True:
                time.sleep(60)
        original(path, value)
        if selected and phase == f"after:{name}":
            print(json.dumps({"phase": phase, "stage": stage, "root": str(root)}), flush=True)
            while True:
                time.sleep(60)

    usage_module._durable_json = paused_write
    pilot.execute(SimpleNamespace(
        hosted_turn=(SESSION_ID, TURN_ID, "user_action"),
        params={"fixture": "cedar"}, request_id="power-loss-request",
    ))
    raise RuntimeError("The requested interruption point was not reached")


def verify(root: Path, stage: str, phase: str) -> dict:
    file_paths = paths(root)
    hashes = {
        name: hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None
        for name, path in file_paths.items()
    }
    raw = {name: json.loads(path.read_text(encoding="utf-8")) for name, path in file_paths.items() if path.exists()}
    witnessed = raw.get("evidence", {}).get("pilot", {}).get("attempts", {})
    expected = "valid-old" if phase == "before:evidence" else "valid-new" if phase == "after:state" else "blocked"
    if phase != "before:evidence":
        witnessed_attempt = witnessed.get(ATTEMPT)
        if not isinstance(witnessed_attempt, dict):
            raise AssertionError("Independent accounting witness lost the attempt")
        if stage == "settle" and witnessed_attempt.get("usage") != [3, 2]:
            raise AssertionError("Independent settlement witness lost provider usage")
    account = store(root)
    try:
        account.reauthorize_pilot()
    except usage_module.PilotBudgetError:
        if expected != "blocked":
            raise AssertionError(f"Recovery blocked at completed boundary {stage}:{phase}")
        return {"result": "blocked", "hashes": hashes, "witnessed": witnessed}
    if expected == "blocked":
        raise AssertionError(f"Partial accounting write was accepted at {stage}:{phase}")
    state = json.loads(file_paths["state"].read_text(encoding="utf-8"))["pilot"]
    attempt = state["attempts"].get(ATTEMPT)
    if stage == "reserve":
        expected_new = phase == "after:state"
        if bool(attempt) != expected_new:
            raise AssertionError("Recovery exposed a reservation at the wrong boundary")
        if attempt is not None:
            try:
                account.reserve_pilot_attempt(ATTEMPT, model=MODEL, max_output_tokens=64)
            except usage_module.PilotBudgetError:
                pass
            else:
                raise AssertionError("Duplicate attempt ID was admitted")
    else:
        if attempt is None:
            raise AssertionError("Settlement lost its durable reservation")
        if ("settled" in attempt) != (phase == "after:state"):
            raise AssertionError("Recovery exposed an inconsistent settlement")
        if "settled" not in attempt:
            try:
                account.reserve_pilot_attempt("second-attempt", model=MODEL, max_output_tokens=64,
                                              require_settled_attempts=True)
            except usage_module.PilotBudgetError:
                pass
            else:
                raise AssertionError("Unsettled reservation did not block another send")
    return {"result": expected,
            "hashes": hashes, "witnessed": witnessed}


def command(args: argparse.Namespace, *parts: str) -> list[str]:
    script = str(REPO / "scripts" / "verify_provider_pilot_power_loss.py")
    if args.mode == "local":
        return [sys.executable, script, *parts]
    return ["ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes", args.ssh_target,
            args.remote_python, args.remote_script, *parts]


def validate_azure_target(args: argparse.Namespace) -> None:
    if not re.fullmatch(r"nova-hosted-proof-[a-z0-9]{8}", args.resource_group):
        raise RuntimeError("Azure resource group is outside the disposable proof namespace")
    account = subprocess.run(
        ["az", "account", "show", "--query", "id", "-o", "tsv"],
        capture_output=True, text=True, check=True, timeout=30,
    ).stdout.strip()
    if account.lower() != args.subscription_id.lower():
        raise RuntimeError("Active Azure subscription differs from the owner-approved subscription")
    def read(*parts: str) -> dict:
        result = subprocess.run(
            ["az", *parts, "--subscription", args.subscription_id, "-o", "json"],
            capture_output=True, text=True, check=True, timeout=30,
        )
        return json.loads(result.stdout)
    group = read("group", "show", "--name", args.resource_group)
    vm = read("vm", "show", "--resource-group", args.resource_group, "--name", args.vm_name)
    disk = vm.get("storageProfile", {}).get("osDisk", {})
    actual = (group.get("id"), vm.get("id"), disk.get("managedDisk", {}).get("id"))
    expected = (args.expected_resource_group_id, args.expected_vm_id, args.expected_disk_id)
    if any(not isinstance(item, str) or not item for item in actual + expected):
        raise RuntimeError("Azure proof resource identity is incomplete")
    if tuple(item.lower() for item in actual) != tuple(item.lower() for item in expected):
        raise RuntimeError("Azure proof resource identity changed")
    if disk.get("diffDiskSettings"):
        raise RuntimeError("Ephemeral OS disk cannot prove persistent recovery")
    public_ip = subprocess.run(
        ["az", "vm", "show", "--resource-group", args.resource_group,
         "--name", args.vm_name, "--subscription", args.subscription_id,
         "--show-details", "--query", "publicIps", "-o", "tsv"],
        capture_output=True, text=True, check=True, timeout=30,
    ).stdout.strip()
    ipaddress.ip_address(args.expected_public_ip)
    if public_ip != args.expected_public_ip or args.ssh_target.rsplit("@", 1)[-1] != public_ip:
        raise RuntimeError("SSH target differs from the approved VM public IP")


def run_case(args: argparse.Namespace, evidence_root: Path, stage: str, phase: str) -> dict:
    case = f"{stage}-{phase.replace(':', '-') }"
    guest_root = str(Path(args.guest_root) / case)
    external = evidence_root / f"{case}.json"
    proc = subprocess.Popen(command(args, "worker", guest_root, stage, phase),
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        assert proc.stdout is not None
        lines: queue.Queue[str] = queue.Queue(maxsize=1)
        threading.Thread(target=lambda: lines.put(proc.stdout.readline()), daemon=True).start()
        receipts = []
        deadline = time.monotonic() + 90
        while True:
            try:
                line = lines.get(timeout=max(0.01, deadline - time.monotonic()))
            except queue.Empty as error:
                raise RuntimeError(f"Worker did not reach {stage}:{phase} within 90 seconds") from error
            if not line:
                raise RuntimeError(f"Worker exited before {stage}:{phase}: {proc.stderr.read() if proc.stderr else ''}")
            item = json.loads(line)
            if "mock_send" in item:
                receipts.append(item)
                durable_external_record(external, {"mock_receipts": receipts, "state": "waiting_for_phase"})
                threading.Thread(target=lambda: lines.put(proc.stdout.readline()), daemon=True).start()
                continue
            marker = item
            break
        expected_receipts = ([{"mock_send": ATTEMPT, "route": "offline_provider_transport"}]
                             if stage == "settle" else [])
        if receipts != expected_receipts:
            raise AssertionError(f"Unexpected mock-send receipts: {receipts!r}")
        if marker != {"phase": phase, "stage": stage, "root": guest_root}:
            raise AssertionError(f"Unexpected interruption marker: {marker!r}")
        # This file is written and flushed outside the guest before the power cut.
        durable_external_record(external, {"marker": marker, "mock_receipts": receipts,
                                           "cut_requested_at": time.time()})
        if args.mode == "local":
            proc.kill()
        else:
            validate_azure_target(args)
            subprocess.run(["az", "vm", "stop", "--resource-group", args.resource_group,
                            "--name", args.vm_name, "--subscription", args.subscription_id,
                            "--skip-shutdown"], check=True, timeout=180)
            subprocess.run(["az", "vm", "start", "--resource-group", args.resource_group,
                            "--name", args.vm_name, "--subscription", args.subscription_id],
                           check=True, timeout=300)
            validate_azure_target(args)
        proc.wait(timeout=30)
        if args.mode == "azure":
            for _ in range(30):
                ready = subprocess.run(command(args, "ready"), capture_output=True, text=True, timeout=30)
                if ready.returncode == 0 and ready.stdout.strip() == "ready":
                    break
                time.sleep(5)
            else:
                raise RuntimeError("Guest did not become reachable; accounting was not verified")
        # Recovery verification is run exactly once. A failed check is evidence,
        # never a transient connectivity condition to retry away.
        result = subprocess.run(command(args, "verify", guest_root, stage, phase),
                                capture_output=True, text=True, timeout=30)
        if result.returncode != 0:
            durable_external_record(external, {"marker": marker, "mock_receipts": receipts,
                                               "verification_failure": result.stderr[-4000:]})
            raise RuntimeError(f"Recovery verification failed for {case}")
        verified = json.loads(result.stdout.strip().splitlines()[-1])
        durable_external_record(external, {"marker": marker, "mock_receipts": receipts,
                                           "recovery": verified})
        return verified
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=30)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    worker_cmd = sub.add_parser("worker")
    worker_cmd.add_argument("root", type=Path)
    worker_cmd.add_argument("stage", choices=("reserve", "settle"))
    worker_cmd.add_argument("phase", choices=PHASES)
    verify_cmd = sub.add_parser("verify")
    verify_cmd.add_argument("root", type=Path)
    verify_cmd.add_argument("stage", choices=("reserve", "settle"))
    verify_cmd.add_argument("phase", choices=PHASES)
    sub.add_parser("ready")
    run = sub.add_parser("run")
    run.add_argument("--mode", choices=("local", "azure"), required=True)
    run.add_argument("--guest-root", required=True)
    run.add_argument("--evidence-root", type=Path, required=True)
    run.add_argument("--resource-group")
    run.add_argument("--vm-name")
    run.add_argument("--subscription-id")
    run.add_argument("--expected-resource-group-id")
    run.add_argument("--expected-vm-id")
    run.add_argument("--expected-disk-id")
    run.add_argument("--expected-public-ip")
    run.add_argument("--ssh-target")
    run.add_argument("--remote-python")
    run.add_argument("--remote-script")
    args = parser.parse_args()
    if args.action == "worker":
        worker(args.root, args.stage, args.phase)
    elif args.action == "verify":
        print(json.dumps(verify(args.root, args.stage, args.phase), sort_keys=True))
    elif args.action == "ready":
        print("ready")
    else:
        if args.mode == "azure" and not all((args.resource_group, args.vm_name, args.ssh_target,
                                              args.remote_python, args.remote_script, args.subscription_id,
                                              args.expected_resource_group_id, args.expected_vm_id,
                                              args.expected_disk_id, args.expected_public_ip)):
            parser.error("Azure mode requires exact subscription, resource, disk, and SSH identities")
        if args.mode == "azure":
            validate_azure_target(args)
        args.evidence_root.mkdir(parents=True, exist_ok=False)
        results = {}
        for stage in ("reserve", "settle"):
            for phase in PHASES:
                results[f"{stage}:{phase}"] = run_case(args, args.evidence_root, stage, phase)["result"]
        print(json.dumps(results, sort_keys=True))


if __name__ == "__main__":
    main()
