"""Dashboard-only checks shared with the offline package. No process or network I/O."""
import math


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


def ready_backend(owned, command, read_listener, probe):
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
    if (backend is None or not backend.is_running() or not owned.root.is_running()
            or tuple(backend.cmdline()[1:]) != command[1:]):
        raise RuntimeError("Dashboard listener is outside this launch.")
    if backend is not owned.root:
        if backend.ppid() != owned.root.pid or backend.username() != owned.root.username():
            raise RuntimeError("Cannot verify dashboard wrapper or owner.")
    ready = probe()
    if read_listener() != pid or not backend.is_running() or not owned.root.is_running():
        raise RuntimeError("Dashboard listener changed during readiness check.")
    return backend if ready is True else None


def verify_shutdown(backend, read_listener, stop):
    """Never switch targets or retry against a replacement listener."""
    if read_listener() != backend.pid or not backend.is_running():
        raise RuntimeError("Cannot verify dashboard shutdown target.")
    if not stop(backend) or backend.is_running() or read_listener() is not None:
        raise RuntimeError("Dashboard shutdown could not be verified.")
