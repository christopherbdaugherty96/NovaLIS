# NovaLIS quickstart

Nova is a Windows-focused alpha. This guide starts the local dashboard and exercises paths that do not need provider credentials. Use a disposable checkout and fictional data for a first run: some development state paths are still checkout-relative.

## Requirements

- Windows and Python 3.10 or newer.
- Enough free disk and memory for the backend. Local model inference has its own resource and model-identity checks.
- A browser for the local dashboard. External providers are optional and remain gated.

## Install and start

In PowerShell:

```powershell
git clone https://github.com/christopherbdaugherty96/NovaLIS.git
cd NovaLIS
python -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install -e .
nova-start
```

Open `http://127.0.0.1:8000/`. The server binds to loopback by default. On Windows, `start_nova.bat` is an optional launcher that waits for readiness and opens the dashboard. Stop the foreground server with Ctrl+C; `stop_nova.bat` is available for the Windows launcher.

## First local checks

In Nova chat, try these explicit requests:

1. `system status` — inspect runtime, capability, and model readiness. A locked or unavailable model should be reported as such.
2. `calendar` — with no local `.ics` configured, Nova should say the calendar is not connected rather than inventing events. To see events, configure `NOVA_CALENDAR_ICS_PATH` to a fictional `.ics` file before startup.
3. `memory save Demo Note: This is fictional portfolio test content.` followed by `memory list` — this writes local memory, so use only fictional text in a disposable checkout.

Web search, live weather/news, hosted reasoning, Shopify, desktop effects, and email drafting have separate configuration, disclosure, or confirmation requirements. Their presence in the registry is not a first-run success guarantee.

## If startup or a check fails

- Read the terminal error and try `system status` if the dashboard is available.
- Check that the Python environment is active and dependencies installed successfully.
- Treat a model lock or insufficient memory as an explicit readiness result; do not lower the preflight limits to force an inference run.
- Keep provider credentials out of a first-run environment. Review [SECURITY.md](SECURITY.md) and [current runtime state](docs/current_runtime/CURRENT_RUNTIME_STATE.md) before configuring an external integration.
