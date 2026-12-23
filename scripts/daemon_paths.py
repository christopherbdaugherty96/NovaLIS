"""Shared state directory for the installed Nova launch and stop commands."""

import os
import sys
from pathlib import Path


def launcher_directory(project: Path) -> Path:
    """Select the runtime location before backend modules resolve their paths."""
    override = os.environ.get("NOVA_RUNTIME_DIR", "").strip()
    if override:
        return Path(override).expanduser() / "logs"

    if sys.platform == "win32":
        # Program Files may appear writable to os.access despite Windows ACLs.
        for key in ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432"):
            root = os.environ.get(key)
            if root and project.is_relative_to(Path(root).resolve()):
                local = os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local"
                runtime = Path(local) / "Nova"
                os.environ["NOVA_RUNTIME_DIR"] = str(runtime)
                return runtime / "logs"

    return project / "scripts" / "pids"
