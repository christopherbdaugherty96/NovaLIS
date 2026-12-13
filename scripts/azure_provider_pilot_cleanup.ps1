# One-time Azure Automation runbook. Schedule independently of the test controller.
# The managed identity must have deletion rights only for the exact disposable group.
param(
    [Parameter(Mandatory = $true)][string]$SubscriptionId,
    [Parameter(Mandatory = $true)][string]$TargetResourceGroup,
    [Parameter(Mandatory = $true)][string]$ExpectedResourceId
)

$ErrorActionPreference = 'Stop'
if ($TargetResourceGroup -cnotmatch '^nova-hosted-proof-[a-z0-9]{8}$') {
    throw 'Target name is outside the disposable proof namespace.'
}
$expected = "/subscriptions/$SubscriptionId/resourceGroups/$TargetResourceGroup"
if ($ExpectedResourceId -ine $expected) {
    throw 'Expected resource ID does not match the exact subscription and group.'
}

Disable-AzContextAutosave -Scope Process | Out-Null
Connect-AzAccount -Identity | Out-Null
Set-AzContext -SubscriptionId $SubscriptionId | Out-Null
$group = Get-AzResourceGroup -Name $TargetResourceGroup -ErrorAction Stop
if ($group.ResourceId -ine $ExpectedResourceId) {
    throw 'Resolved group identity differs from the owner-approved target.'
}

Remove-AzResourceGroup -Id $group.ResourceId -Force -ErrorAction Stop | Out-Null
Write-Output "Deletion requested for $ExpectedResourceId"
# The controller must independently verify deletion and all chargeable child
# resources. A successful request alone is not a cleanup receipt.
