from fastapi.testclient import TestClient
from uuid import uuid4
from main import app

client = TestClient(app)


def test_health() -> None:
    assert client.get("/health").status_code == 200

def test_seed_alert_is_readable() -> None:
    response = client.get("/alerts/alert-001")
    assert response.status_code == 200
    assert response.json()["severity"] == "critical"

def test_get_unknown_alert_404() -> None:
    response = client.get("/alerts/some_strage_id")
    assert response.status_code == 404

def test_create_alert_201() -> None:
    request = {
        "alert_code": "123123",
        "description": "test_alert",
        "severity": "warning"
    }

    response = client.post("/alerts", json=request)
    assert response.status_code == 201

    data = response.json()

    assert data["alert_code"] == request["alert_code"]
    assert data["description"] == request["description"]
    assert data["severity"] == request["severity"]
    assert data["status"] == "open"
    assert "id" in data

    response = client.post(f"/alerts/delete_alert/{data["id"]}")
    assert response.status_code == 200

def test_publish_existing_alert_409() -> None:
    request = {
        "alert_code": str(uuid4()),
        "description": "test_alert",
        "severity": "warning"
    }

    response = client.post("/alerts", json=request)
    assert response.status_code == 201

    response = client.post("/alerts", json=request)
    assert response.status_code == 409

def test_deleting_exiting_alert_200() -> None:
    request = {
        "alert_code": str(uuid4()),
        "description": "test_alert",
        "severity": "warning"
    }

    create_response = client.post("/alerts", json=request)
    assert create_response.status_code == 201
    alert_id = create_response.json()["id"]

    print(f"alert_id: {alert_id}")
    response = client.post(f"/alerts/delete_alert/{alert_id}")
    assert response.status_code == 200

def test_deleting_unknown_alert_404() -> None:
    response = client.post("/alerts/delete_alert/some_unknown_alert")
    assert response.status_code == 404

def test_create_invalid_payload_422() -> None:
    request = {
        "alert_code": "",
        "description": "T",
        "severity": "Unknown",
    }

    response = client.post("/alerts", json=request)
    assert response.status_code == 422

def test_acknowledge_alert_200() -> None:
    request = {
        "alert_code": "ares-12",
        "description": "NUCLEAR_HIGH",
        "severity": "critical",
    }

    create_response = client.post(f"/alerts", json=request)
    assert create_response.status_code == 201
    assert create_response.json()["status"] == "open"

    alert_id = create_response.json()["id"]
    response = client.post(f"/alerts/{alert_id}/acknowledge")

    assert response.status_code == 200
    assert response.json()["id"] == alert_id
    assert response.json()["status"] == "acknowledged"

def test_acknowledge_unknown_alert_404() -> None:
    response = client.post("/alerts/AOAOAOA/acknowledge")
    assert response.status_code == 404

def test_acknowledge_acknowledged_alert_409() -> None:
    request = {
        "alert_code": str(uuid4),
        "description": "SOME_FAILURE",
        "severity": "warning",
    }

    create_response = client.post("/alerts", json=request)
    assert create_response.status_code == 201
    alert_id = create_response.json()["id"]

    response = client.post(f"/alerts/{alert_id}/acknowledge")
    assert response.status_code == 200

    response = client.post(f"/alerts/{alert_id}/acknowledge")
    assert response.status_code == 409

# END
