"""Offline and VM power-loss proof for the isolated hosted-pilot accounting store.

No provider credential or network transport is loaded. Azure mode requires an
already provisioned, owner-approved disposable VM with SSH and this repo installed.
The controller keeps evidence on the controller machine, outside the guest disk.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "nova_backend"))

usage_module = importlib.import_module("src.usage.provider_usage_store")


MODEL = "gpt-5.4-mini-2026-03-17"
ATTEMPT = "power-loss-proof-attempt"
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


def initialize(root: Path, stage: str) -> usage_module.ProviderUsageStore:
    account = store(root)
    account.initialize_pilot(
        ceiling_nanos=610_000_000, model=MODEL, context_token_bound=400_000,
        output_token_bound=64, input_nanos_per_token=750, output_nanos_per_token=4_500,
    )
    if stage == "settle":
        account.reserve_pilot_attempt(ATTEMPT, model=MODEL, max_output_tokens=64)
    return account


def worker(root: Path, stage: str, phase: str) -> None:
    if root.exists():
        raise RuntimeError("Proof root must be fresh; never overwrite a prior crash disk")
    root.mkdir(parents=True)
    account = initialize(root, stage)
    if stage == "settle":
        # A mocked send receipt exists before settlement, after durable reserve.
        print(json.dumps({"mock_send": ATTEMPT}), flush=True)
    targets = {path.resolve(): name for name, path in paths(root).items()}
    original = usage_module._durable_json

    def paused_write(path: Path, value: dict) -> None:
        name = targets.get(Path(path).resolve())
        if name is not None and phase == f"before:{name}":
            print(json.dumps({"phase": phase, "stage": stage, "root": str(root)}), flush=True)
            while True:
                time.sleep(60)
        original(path, value)
        if name is not None and phase == f"after:{name}":
            print(json.dumps({"phase": phase, "stage": stage, "root": str(root)}), flush=True)
            while True:
                time.sleep(60)

    usage_module._durable_json = paused_write
    if stage == "reserve":
        account.reserve_pilot_attempt(ATTEMPT, model=MODEL, max_output_tokens=64)
    else:
        account.settle_pilot_attempt(ATTEMPT, input_tokens=3, output_tokens=2)
    raise RuntimeError("The requested interruption point was not reached")


def verify(root: Path, stage: str, phase: str) -> dict:
    file_paths = paths(root)
    hashes = {
        name: hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None
        for name, path in file_paths.items()
    }
    raw = {name: json.loads(path.read_text(encoding="utf-8")) for name, path in file_paths.items() if path.exists()}
    witnessed = raw.get("evidence", {}).get("pilot", {}).get("attempts", {})
    account = store(root)
    try:
        account.reauthorize_pilot()
    except usage_module.PilotBudgetError:
        # A partial durable write must fail closed. The independent witness
        # still records the reservation/settlement when its write completed.
        if phase != "before:evidence" and ATTEMPT not in witnessed:
            raise AssertionError("Partial write lost its independent attempt witness")
        return {"result": "blocked", "hashes": hashes, "witnessed": witnessed}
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
    return {"result": "valid-new" if phase == "after:state" else "valid-old",
            "hashes": hashes, "witnessed": witnessed}


def command(args: argparse.Namespace, *parts: str) -> list[str]:
    script = str(REPO / "scripts" / "verify_provider_pilot_power_loss.py")
    if args.mode == "local":
        return [sys.executable, script, *parts]
    return ["ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes", args.ssh_target,
            args.remote_python, args.remote_script, *parts]


def run_case(args: argparse.Namespace, evidence_root: Path, stage: str, phase: str) -> dict:
    case = f"{stage}-{phase.replace(':', '-') }"
    guest_root = str(Path(args.guest_root) / case)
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
                threading.Thread(target=lambda: lines.put(proc.stdout.readline()), daemon=True).start()
                continue
            marker = item
            break
        if receipts != ([{"mock_send": ATTEMPT}] if stage == "settle" else []):
            raise AssertionError(f"Unexpected mock-send receipts: {receipts!r}")
        if marker != {"phase": phase, "stage": stage, "root": guest_root}:
            raise AssertionError(f"Unexpected interruption marker: {marker!r}")
        # This file is written and flushed outside the guest before the power cut.
        external = evidence_root / f"{case}.json"
        durable_external_record(external, {"marker": marker, "mock_receipts": receipts,
                                           "cut_requested_at": time.time()})
        if args.mode == "local":
            proc.kill()
        else:
            subprocess.run(["az", "vm", "stop", "--resource-group", args.resource_group,
                            "--name", args.vm_name, "--skip-shutdown"], check=True, timeout=180)
            subprocess.run(["az", "vm", "start", "--resource-group", args.resource_group,
                            "--name", args.vm_name], check=True, timeout=300)
        proc.wait(timeout=30)
        for retry in range(30):
            result = subprocess.run(command(args, "verify", guest_root, stage, phase),
                                    capture_output=True, text=True, timeout=30)
            if result.returncode == 0:
                verified = json.loads(result.stdout.strip().splitlines()[-1])
                durable_external_record(external, {"marker": marker, "mock_receipts": receipts,
                                                   "recovery": verified})
                return verified
            if args.mode == "local":
                raise RuntimeError(result.stderr)
            time.sleep(5)
        raise RuntimeError(f"Guest did not pass recovery verification: {result.stderr}")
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
    run = sub.add_parser("run")
    run.add_argument("--mode", choices=("local", "azure"), required=True)
    run.add_argument("--guest-root", required=True)
    run.add_argument("--evidence-root", type=Path, required=True)
    run.add_argument("--resource-group")
    run.add_argument("--vm-name")
    run.add_argument("--ssh-target")
    run.add_argument("--remote-python")
    run.add_argument("--remote-script")
    args = parser.parse_args()
    if args.action == "worker":
        worker(args.root, args.stage, args.phase)
    elif args.action == "verify":
        print(json.dumps(verify(args.root, args.stage, args.phase), sort_keys=True))
    else:
        if args.mode == "azure" and not all((args.resource_group, args.vm_name, args.ssh_target,
                                              args.remote_python, args.remote_script)):
            parser.error("Azure mode requires VM, resource group, SSH target, Python, and script paths")
        args.evidence_root.mkdir(parents=True, exist_ok=False)
        results = {}
        for stage in ("reserve", "settle"):
            for phase in PHASES:
                results[f"{stage}:{phase}"] = run_case(args, args.evidence_root, stage, phase)["result"]
        print(json.dumps(results, sort_keys=True))


if __name__ == "__main__":
    main()
