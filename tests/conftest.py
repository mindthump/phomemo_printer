import pytest

import phomemo_cli


@pytest.fixture
def sent(monkeypatch):
    """Capture what would go to the printer instead of touching Bluetooth."""
    calls = []
    monkeypatch.setattr(phomemo_cli, "send_ble", lambda chunks, **kw: calls.append(("ble", chunks)))
    monkeypatch.setattr(phomemo_cli, "send_serial", lambda chunks: calls.append(("serial", chunks)))
    return calls
