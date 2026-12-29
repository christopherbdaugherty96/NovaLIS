import subprocess
from types import SimpleNamespace

import pytest
from src.system_control import system_control_executor as control


@pytest.mark.parametrize("output", ["", "15\n85", "garbage", "101"])
def test_windows_brightness_rejects_untrusted_baseline(monkeypatch, output):
    writes = []

    def fake(args, **kwargs):
        if "WmiSetBrightness(" in args[-1] and "CurrentBrightness" not in args[-1]:
            writes.append(args)
        return SimpleNamespace(returncode=0, stdout=output)

    monkeypatch.setattr(control.platform, "system", lambda: "Windows")
    monkeypatch.setattr(control.subprocess, "run", fake)
    assert not control.SystemControlExecutor().set_brightness("up")
    assert not writes


@pytest.mark.skipif(control.platform.system() != "Windows", reason="Windows PowerShell syntax")
@pytest.mark.parametrize(("case", "ok", "writes"), [
    ("single", True, 1), ("zero", True, 0), ("multiple", False, 0),
    ("missing", False, 0), ("wrong_method", False, 0), ("multiple_methods", False, 0),
    ("bad_status", False, 1), ("unchanged", False, 1), ("switched", False, 1),
])
def test_panel_selection_and_readback(monkeypatch, case, ok, writes):
    # Substitute both data sources before executing any PowerShell.
    fixture = """
$script:reads = 0
function Fake-Panel {
    $script:reads++
    if ($case -eq 'missing') { return }
    $name = if ($case -eq 'switched' -and $script:reads -gt 1) { 'B' } else { 'A' }
    $level = if ($case -eq 'zero') { 0 } elseif ($script:reads -eq 1 -or $case -eq 'unchanged') { 30 } else { 40 }
    $panel = [pscustomobject]@{Active=$true;InstanceName=$name;CurrentBrightness=[byte]$level}
    $panel
    if ($case -eq 'multiple') { $panel }
}
function Fake-Methods {
    $name = if ($case -eq 'wrong_method') { 'B' } else { 'A' }
    $obj = [pscustomobject]@{Active=$true;InstanceName=$name}
    Add-Member -InputObject $obj -MemberType ScriptMethod -Name RecordWrite -Value {
        param($timeout,$value)
        [Console]::Error.WriteLine("write:$value")
        return @{ReturnValue=[int]($case -eq 'bad_status')}
    }
    $obj
    if ($case -eq 'multiple_methods') { $obj }
}
"""
    observed = []
    run = subprocess.run

    def fake(args, **kwargs):
        script = args[-1].replace("Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightnessMethods", "Fake-Methods")
        script = script.replace("Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightness", "Fake-Panel")
        script = script.replace(".WmiSetBrightness(", ".RecordWrite(")
        assert "wmi" not in script.lower()
        result = run([*args[:-1], "$case = '" + case + "'\n" + fixture + script], **kwargs)
        observed.append([line for line in result.stderr.splitlines() if line.startswith("write:")])
        return result

    monkeypatch.setattr(control, "subprocess", SimpleNamespace(run=fake))
    executor = control.SystemControlExecutor()
    assert (executor.set_brightness("set", 0) if case == "zero" else executor.set_brightness("up")) is ok
    assert observed == [["write:40"] * writes]
