# Hosted pilot Windows power-loss proof — review draft

Status: offline controller and synthetic external mock-receipt capture exercised;
Azure execution and actual provider-path correlation remain unverified. This
document grants no provider or VM authority.

## Scope and invariant

Use only a disposable Windows Server VM and synthetic pilot accounting. Do not
copy production state, credentials, or personal data. The guest uses a persistent
managed OS disk, not an ephemeral disk. Controller evidence lives on a separate
machine and is exported before deleting the guest. No OpenAI request is made.

The accounting write order in `ProviderUsageStore._write_pilot` is independent
control evidence, digest checkpoint, then usage state. The controller
`scripts/verify_provider_pilot_power_loss.py` pauses immediately before and
after each file write during reservation and settlement: 12 cases. It records
each reached phase outside the guest, forces an abrupt VM stop, starts the same
disk, and verifies the recovered state. It rejects an unwitnessed attempt,
duplicate attempt ID, inconsistent settlement, or admission of a second send
while an earlier reservation remains unsettled. A partial write must block
until reconciliation. The local `run --mode local` test kills only the worker
process; it does not prove hypervisor-level durability.

## Owner setup and subscription quote

1. Owner checks eligibility for an Azure Free account. New eligible customers
   may receive $200 credit for 30 days. Do not assume eligibility or convert to
   pay-as-you-go without separate owner approval.
2. Owner creates the account and selects an East US subscription. Record its
   subscription ID, remaining credit, quotas, tax treatment, and the portal
   estimate for Windows `Standard_D4s_v5`, E10 LRS 128 GiB OS disk, one Standard
   static IPv4 address, network egress, and one Azure Automation runbook.
3. Stop if the subscription cannot create the VM or if the eight-hour estimate
   plus cleanup resources exceeds the approved $10 ceiling. A budget alert is
   informational; it is not a hard cap.

## Provisioning plan (not authorized to execute)

1. Install Azure CLI on the controller, authenticate interactively, and pin the
   exact subscription. Create two uniquely named resource groups: one for the
   disposable VM and one for the independent cleanup automation.
2. In the VM group, provision Windows Server with `Standard_D4s_v5`, E10 LRS OS
   disk, and one Standard static IPv4. Restrict the NSG to SSH TCP 22 from the
   controller's current public IP only. Enable Windows OpenSSH Server and
   key-based login. Do not expose RDP or Nova ports.
3. Verify the guest's Python version, checked-out source commit, 128 GiB
   persistent disk, Windows file-cache policy, and `MoveFileExW` write-through
   availability. Put the synthetic proof roots on that disk. Do not restore a
   snapshot between a stop and its recovery check.
4. Before starting the VM proof, provision an independent, one-time Azure
   Automation runbook from `scripts/azure_provider_pilot_cleanup.ps1` in the
   *other* resource group. Give its managed identity
   permission limited to deleting the disposable VM group. Schedule it for no
   later than eight hours after VM creation. Prove the runbook can delete a
   separate empty sacrificial resource group first, then verify its schedule,
   target group ID, identity, and next run time. Configure VM auto-shutdown as
   a second guard; it does not delete charged disks or IPs.
5. Record resource IDs, creation time, deadline, quote, source SHA, VM image,
   disk SKU, Python/dependency versions, and the external evidence directory.

## Power cut and recovery sequence

Run the controller from outside the VM with `run --mode azure`, passing exact
resource group, VM name, SSH target, remote Python/script paths, guest root,
and a fresh external evidence directory. The controller must see a phase marker
over SSH and flush it locally before issuing `az vm stop --skip-shutdown`.
Then it must start the VM, reconnect to the same disk, and run the verifier.
Every case uses a fresh isolated guest directory. A failed or ambiguous case
stops the run; do not reauthorize or send a provider request to force a pass.

The controller records one synthetic mock-send receipt before each settlement
cut and zero before each reservation cut. The remaining end-to-end check must
correlate the existing mocked provider transport's actual send receipts with
the accounting witness across a forced power cut. The accounting controller
does not itself prove the transport send boundary. No live provider may be
enabled until that check and all 12 hypervisor interruption cases pass on
Windows.

## Cleanup and verification

After exporting and hashing evidence, delete the disposable VM resource group
with `az group delete --name <exact-group> --yes`; poll `az group exists` until
false and list any remaining disks, public IPs, NICs, and snapshots by the
recorded resource IDs. Verify the independent automation runbook succeeded or
cancel its future schedule only after the VM group is confirmed absent. Delete
its separate automation group after saving its job record. Check cost analysis
for residual charges over the next billing cycle. Do not treat deallocation as
resource cleanup.

## Cost and decision gate

Eight-hour public East US estimate: Windows compute ~$3.01, E10 disk ~$0.11,
static public IP ~$0.04, total ~$3.16 before incidental network/automation
charges and tax. The later OpenAI synthetic pilot has a separate $0.61
application ceiling; it is not part of the VM proof. Subscription-specific
pricing, free credit, and a verified independent deletion schedule are required
before owner approval for provisioning. Azure budget alerts and prepaid API
credits are not instantaneous hard spending limits.
