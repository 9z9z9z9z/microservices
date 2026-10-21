
import pytest

from alert_service.backend.main import Alert, store


def seed_alerts() -> dict[str, Alert]:
    return {
        "alert-001": Alert(
            id="alert-001",
            alert_code="press-07",
            description="TEMP_HIGH",
            severity="critical",
            status="open",
        ),
        "alert-002": Alert(
            id="alert-002",
            alert_code="flow-02",
            description="FLOW_LOW",
            severity="warning",
            status="acknowledged",
        ),
    }


@pytest.fixture(autouse=True)
def reset_store():
    # Подготовка перед каждым тестом
    store.clear()
    store.update(seed_alerts())

    yield

    # Очистка после каждого теста
    store.clear()
    store.update(seed_alerts())
