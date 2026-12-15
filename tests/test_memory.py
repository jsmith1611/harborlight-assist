"""Container memory for /health, read from fake cgroup folders."""

from app.memory import container_memory


def test_cgroup_v2(tmp_path):
    (tmp_path / "memory.current").write_text("314572800\n")  # 300 MB
    (tmp_path / "memory.peak").write_text("440401920\n")  # 420 MB
    (tmp_path / "memory.max").write_text("536870912\n")  # 512 MB
    assert container_memory(tmp_path) == {"current_mb": 300, "peak_mb": 420, "limit_mb": 512}


def test_cgroup_v1_and_no_limit(tmp_path):
    (tmp_path / "memory").mkdir()
    (tmp_path / "memory" / "memory.usage_in_bytes").write_text("104857600")
    (tmp_path / "memory" / "memory.limit_in_bytes").write_text("max")
    assert container_memory(tmp_path) == {"current_mb": 100, "peak_mb": None, "limit_mb": None}


def test_not_in_a_container(tmp_path):
    assert container_memory(tmp_path) is None
