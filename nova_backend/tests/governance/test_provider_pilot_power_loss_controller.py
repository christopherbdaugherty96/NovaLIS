"""Offline safeguards for the disposable Windows power-loss controller."""

import argparse
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

_script = Path(__file__).resolve().parents[3] / "scripts" / "verify_provider_pilot_power_loss.py"
_spec = importlib.util.spec_from_file_location("provider_pilot_power_loss_proof", _script)
assert _spec is not None and _spec.loader is not None
proof = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(proof)


def azure_args():
    subscription = "00000000-0000-0000-0000-000000000001"
    group = "nova-hosted-proof-abcdef12"
    group_id = f"/subscriptions/{subscription}/resourceGroups/{group}"
    return argparse.Namespace(
        subscription_id=subscription, resource_group=group, vm_name="proof-vm",
        expected_resource_group_id=group_id,
        expected_vm_id=f"{group_id}/providers/Microsoft.Compute/virtualMachines/proof-vm",
        expected_disk_id=f"{group_id}/providers/Microsoft.Compute/disks/proof-disk",
        expected_public_ip="203.0.113.8", ssh_target="proof-user@203.0.113.8",
    )


def fake_azure(monkeypatch, args, *, disk=None, ephemeral=False, subscription=None):
    def run(command, **_kwargs):
        if command[:3] == ["az", "account", "show"]:
            return SimpleNamespace(stdout=subscription or args.subscription_id)
        if command[:3] == ["az", "group", "show"]:
            return SimpleNamespace(stdout=json.dumps({"id": args.expected_resource_group_id}))
        if command[:3] == ["az", "vm", "show"]:
            if "--show-details" in command:
                return SimpleNamespace(stdout="203.0.113.8")
            return SimpleNamespace(stdout=json.dumps({
                "id": args.expected_vm_id,
                "storageProfile": {"osDisk": {
                    "managedDisk": {"id": disk or args.expected_disk_id},
                    "diffDiskSettings": {"option": "Local"} if ephemeral else None,
                }},
            }))
        raise AssertionError(f"Unexpected Azure command: {command}")
    monkeypatch.setattr(proof.subprocess, "run", run)


def test_exact_persistent_azure_target_is_admitted(monkeypatch):
    args = azure_args()
    fake_azure(monkeypatch, args)
    proof.validate_azure_target(args)


@pytest.mark.parametrize("alteration", ["group", "subscription", "disk", "ephemeral", "ssh"])
def test_changed_or_ephemeral_azure_target_is_rejected(monkeypatch, alteration):
    args = azure_args()
    fake_azure(
        monkeypatch, args,
        subscription="different-subscription" if alteration == "subscription" else None,
        disk="different-disk" if alteration == "disk" else None,
        ephemeral=alteration == "ephemeral",
    )
    if alteration == "group":
        args.resource_group = "production"
    if alteration == "ssh":
        args.ssh_target = "proof-user@203.0.113.9"
    with pytest.raises(RuntimeError):
        proof.validate_azure_target(args)


def test_missing_independent_witness_fails_recovery(tmp_path):
    root = tmp_path / "guest" / "reserve-after-evidence"
    root.mkdir(parents=True)
    proof.initialize(root)
    with pytest.raises(AssertionError, match="Independent accounting witness"):
        proof.verify(root, "reserve", "after:evidence")
