from fastapi.testclient import TestClient
from main import app

client = TestClient(app)


def test_health() -> None:
    assert client.get("/health").status_code == 200


def test_seed_alert_is_readable() -> None:
    response = client.get("/alerts/alert-001")
    assert response.status_code == 200
    assert response.json()["severity"] == "critical"

