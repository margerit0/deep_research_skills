"""Install the offline boundary before collection imports construct models."""

import pytest

from tests.offline_isolation import configure_environment, counters

OFFLINE_DIRECTORY = configure_environment()


def pytest_configure(config):
    # Never enumerate or clean the shared Windows pytest-of-user directory.
    # Each invocation owns a fresh root, including all tmp_path fixtures.
    config.option.basetemp = str(OFFLINE_DIRECTORY / "pytest")
    config.addinivalue_line("markers", "offline_blocked_probe: intentionally exercise the offline network/storage rejection")


@pytest.fixture(autouse=True)
def reject_unexpected_external_attempts(request):
    before = counters()
    yield
    if request.node.get_closest_marker("offline_blocked_probe") is None:
        after = counters()
        assert after["blocked_connections"] == before["blocked_connections"], "Unexpected external/local service attempt was blocked; install the intended transport substitute"
        assert after["blocked_storage_attempts"] == before["blocked_storage_attempts"], "Unexpected normal storage/environment attempt was blocked; use this invocation's isolated directory"
