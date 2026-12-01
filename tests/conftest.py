import pytest

pytest_plugins = "pytest_homeassistant_custom_component"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    yield


@pytest.fixture(autouse=True)
def reset_source_cooldown():
    from custom_components.heizoel24 import api

    api._cooldown_until.clear()
    yield
    api._cooldown_until.clear()
