from src.audit import runtime_auditor as ra


def test_each_endpoint_file_changes_runtime_only(monkeypatch):
    folder = ra.PROJECT_ROOT / "nova_backend/src/system_control"
    paths = ra._fingerprinted_runtime_surface_paths()
    before = ra._runtime_fingerprint([19])
    original = ra._stable_hash_bytes
    for name in ("system_control_executor.py", "_endpoint_com.py", "endpoint_volume.py"):
        target = (folder / name).resolve()
        assert target in paths
        assert target not in ra.ALLOWED_READ_PATHS
        with monkeypatch.context() as patch:

            def changed(path, selected=target):
                return original(path) + (b"mutation" if path == selected else b"")

            patch.setattr(ra, "_stable_hash_bytes", changed)
            after = ra._runtime_fingerprint([19])
        assert after["runtime_surface_hash"] != before["runtime_surface_hash"]
        assert after["runtime_fingerprint_hash"] != before["runtime_fingerprint_hash"]
        assert after["enabled_capability_ids_hash"] == before["enabled_capability_ids_hash"]
