import config
from server.app import mcp


def test_tests_run_offline():
    assert config.load_settings().offline is True


def test_settings_repr_hides_sam_key(monkeypatch):
    monkeypatch.setenv("SAM_API_KEY", "secret-value")
    assert "secret-value" not in repr(config.load_settings())


def test_server_instance_exists():
    assert mcp.name == "afs-capture"
