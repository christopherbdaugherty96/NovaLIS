"""Dashboard-only checks shared with the offline package. No process or network I/O."""
import math
import os
import sys


def environment(verified_trial):
    if verified_trial.get("NOVA_RUNTIME_PROFILE") != "trial":
        raise ValueError("isolated trial required")
    return dict(verified_trial, NOVA_DASHBOARD_ONLY="1", NOVA_DAILY_QWEN="0",
                OLLAMA_NO_CLOUD="1", OLLAMA_FALLBACK_MODEL=" ", NOVA_HOST="127.0.0.1")


def dashboard_admitted(samples, final):
    def safe(sample, initial):
        if not isinstance(sample, (list, tuple)) or len(sample) != 4:
            return False
        ram, percent, commit, disk = sample
        return (all(type(n) in (int, float) and math.isfinite(n) and n >= 0 for n in sample)
                and percent <= 95 and (ram > 2200 if initial else ram >= 2048)
                and min(commit, disk) >= 3072)
    return (isinstance(samples, (list, tuple)) and len(samples) == 3
            and all(safe(s, True) for s in samples) and safe(final, False))


def inference_admitted():
    return False  # Separate daily package retains q.safe(admission=True) per request.


def readiness(status, visible, commands_ready):
    if not (isinstance(status, dict) and status.get("inference_blocked") is True and status.get("ready") is False
            and status.get("status") == "unavailable" and "active_model" in status
            and status["active_model"] is None and "fallback_model" in status
            and status["fallback_model"] is None and status.get("using_fallback") is False
            and status.get("note") == "Dashboard only. Model chat is off."):
        raise ValueError("model-off state unverified")
    if not (visible is True and commands_ready is True):
        return "Backend only. Dashboard unverified. Model chat is off."
    return "Dashboard ready. Model chat is off. Commands require permission."


def listener_pid(connections, host, port):
    """An unknown, ambiguous or wildcard bind is a conflict, never a free port."""
    if host not in ("127.0.0.1", "::1"):
        raise RuntimeError("Expected a literal loopback bind.")
    listeners = []
    for conn in connections:
        if conn.status != "LISTEN":
            continue
        if not conn.laddr:
            raise RuntimeError("Unknown listener address.")
        if conn.laddr.port == port:
            listeners.append(conn)
    if not listeners:
        return None
    listener = listeners[0]
    if (len(listeners) != 1 or listener.laddr.ip != host
            or type(listener.pid) is not int or listener.pid <= 0):
        raise RuntimeError("Cannot identify a unique local dashboard listener.")
    return listener.pid


def verify_interpreter(backend, root, command):
    """Bind both the reported image and argv[0] to this Python invocation."""
    def matches(process, expected):
        argv = process.cmdline()
        return (os.path.isabs(expected) and argv and tuple(argv[1:]) == command[1:]
                and os.path.normcase(process.exe()) == os.path.normcase(expected)
                and os.path.normcase(argv[0]) == os.path.normcase(expected))

    if not matches(root, command[0]):
        raise RuntimeError("Unexpected dashboard launcher executable or command.")
    if backend is not root:
        # Windows venv redirects python.exe to its specific base interpreter.
        if (backend.ppid() != root.pid or backend.username() != root.username()
                or not matches(backend, sys._base_executable)):
            raise RuntimeError("Unexpected dashboard child identity.")


def ready_backend(owned, command, read_listener, probe, read_model):
    """Only probe the admitted process or its observed wrapper child."""
    pid = read_listener()
    # A Windows interpreter wrapper may have spawned a child since the last poll.
    owned.observe()
    if owned.observation_failed or owned.root is None:
        raise RuntimeError("Cannot verify dashboard process ownership.")
    if pid is None:
        return None
    backend = owned.root if owned.root.pid == pid else owned.children.get(pid)
    # psutil's retained Process checks creation identity as well as PID.
    if backend is None or not backend.is_running() or not owned.root.is_running():
        raise RuntimeError("Dashboard listener is outside this launch.")

    def recheck():
        if read_listener() != pid or not backend.is_running() or not owned.root.is_running():
            raise RuntimeError("Dashboard listener changed during readiness check.")
        verify_interpreter(backend, owned.root, command)

    verify_interpreter(backend, owned.root, command)
    healthy = probe()
    recheck()
    if healthy is not True:
        return None
    readiness(read_model(), visible=False, commands_ready=False)
    recheck()
    return backend


def verify_shutdown(backend, read_listener, stop):
    """Never switch targets or retry against a replacement listener."""
    if read_listener() != backend.pid or not backend.is_running():
        raise RuntimeError("Cannot verify dashboard shutdown target.")
    if not stop(backend) or backend.is_running() or read_listener() is not None:
        raise RuntimeError("Dashboard shutdown could not be verified.")
