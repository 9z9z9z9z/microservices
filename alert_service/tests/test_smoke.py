from fastapi.testclient import TestClient
from uuid import uuid4
from alert_service.backend.main import app

client = TestClient(app)


def test_health() -> None:
    assert client.get("/health").status_code == 200


def test_health_live_and_ready() -> None:
    assert client.get("/health/live").status_code == 200
    ready = client.get("/health/ready")
    assert ready.status_code == 200
    assert ready.json() == {"status": "ready", "database": "ok"}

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

    alert_id = data["id"]
    response = client.post(f"/alerts/delete_alert/{alert_id}")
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
        "alert_code": str(uuid4()),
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

def test_filter_by_status() -> None:
    response = client.get(
        "/alerts",
        params={"status": "acknowledged"},
    )

    assert response.status_code == 200

    assert [
        item["id"] for item in response.json()
    ] == ["alert-002"]

def test_filter_by_two_fields() -> None:
    response = client.get(
        "/alerts",
        params={
            "alert_code": "press-07",
            "status": "open",
        },
    )

    assert response.status_code == 200

    data = response.json()

    assert len(data) == 1
    assert data[0]["id"] == "alert-001"
    assert data[0]["alert_code"] == "press-07"
    assert data[0]["status"] == "open"

def test_filter_invalid_status_422() -> None:
    response = client.get(
        "/alerts",
        params={"status": "closed"},
    )

    assert response.status_code == 422

def test_filter_contradictory_filters_400() -> None:
    response = client.get(
        "/alerts",
        params={
            "alert_code": "press-07",
            "status": "acknowledged",
        },
    )

    assert response.status_code == 400

def test_patch_changes_only_provided_field() -> None:
    response = client.patch(
        "/alerts/alert-001",
        json={"description": "TEMP_CRITICAL"},
    )

    assert response.status_code == 200

    data = response.json()

    assert data["id"] == "alert-001"
    assert data["description"] == "TEMP_CRITICAL"

    # Остальные поля не изменились.
    assert data["alert_code"] == "press-07"
    assert data["severity"] == "critical"
    assert data["status"] == "open"

def test_patch_empty_payload_400() -> None:
    response = client.patch(
        "/alerts/alert-001",
        json={},
    )

    assert response.status_code == 400

def test_patch_reopen_acknowledged_alert_409() -> None:
    response = client.patch(
        "/alerts/alert-002",
        json={"status": "open"},
    )

    assert response.status_code == 409

def test_creation_returns_location_header() -> None:
    request = {
        "alert_code": f"test-{uuid4()}",
        "description": "LAB_TEST",
        "severity": "warning",
    }

    response = client.post("/alerts", json=request)

    assert response.status_code == 201

    data = response.json()

    assert "id" in data
    assert response.headers["location"] == f"/alerts/{data['id']}"

def test_http_request_diagnostic_headers() -> None:
    response = client.get(
        "/health",
        headers={"X-Request-ID": "lab2-check"},
    )

    assert response.status_code == 200

    assert response.headers["x-request-id"] == "lab2-check"

    process_time = float(
        response.headers["x-process-time-ms"]
    )

    assert process_time >= 0

# END
