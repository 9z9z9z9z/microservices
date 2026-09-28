from copy import deepcopy
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from main import Attempt, app, store


client = TestClient(app)

INITIAL_STORE = deepcopy(store)


@pytest.fixture(autouse=True)
def reset_store():
    store.clear()
    store.update(deepcopy(INITIAL_STORE))

    yield

    store.clear()
    store.update(deepcopy(INITIAL_STORE))


def test_health() -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json()["service"] == "assessment-service"
    assert response.json()["status"] == "ok"


def test_seed_attempt_is_started() -> None:
    response = client.get("/attempts/attempt-001")

    assert response.status_code == 200
    assert response.json()["id"] == "attempt-001"
    assert response.json()["status"] == "started"
    assert response.json()["score"] is None


def test_can_start_attempt() -> None:
    payload = {
        "student_id": "student-new",
        "assessment_id": "msa-new",
    }

    response = client.post("/attempts", json=payload)

    assert response.status_code == 201
    assert response.json()["student_id"] == "student-new"
    assert response.json()["assessment_id"] == "msa-new"
    assert response.json()["status"] == "started"
    assert response.json()["score"] is None


def test_cannot_start_second_active_attempt() -> None:
    payload = {
        "student_id": "student-duplicate",
        "assessment_id": "msa-duplicate",
    }

    first_response = client.post("/attempts", json=payload)

    assert first_response.status_code == 201
    assert first_response.json()["status"] == "started"

    before = client.get("/attempts").json()

    second_response = client.post("/attempts", json=payload)

    assert second_response.status_code == 409
    assert second_response.json()["detail"] == "Started attempt already exists"

    after = client.get("/attempts").json()

    assert after == before


def test_can_submit_attempt() -> None:
    payload = {
        "student_id": "student-submit",
        "assessment_id": "msa-submit",
    }

    create_response = client.post("/attempts", json=payload)

    assert create_response.status_code == 201

    attempt_id = create_response.json()["id"]

    submit_response = client.post(
        f"/attempts/{attempt_id}/submit",
        json={"score": 91},
    )

    assert submit_response.status_code == 200
    assert submit_response.json()["id"] == attempt_id
    assert submit_response.json()["status"] == "submitted"
    assert submit_response.json()["score"] == 91


def test_invalid_score_returns_422_without_changes() -> None:
    payload = {
        "student_id": "student-invalid-score",
        "assessment_id": "msa-invalid-score",
    }

    create_response = client.post("/attempts", json=payload)

    assert create_response.status_code == 201

    attempt_id = create_response.json()["id"]

    before = client.get(f"/attempts/{attempt_id}").json()

    submit_response = client.post(
        f"/attempts/{attempt_id}/submit",
        json={"score": 101},
    )

    assert submit_response.status_code == 422
    assert submit_response.json()["detail"]

    after = client.get(f"/attempts/{attempt_id}").json()

    assert after == before
    assert after["status"] == "started"
    assert after["score"] is None


def test_repeated_submit_returns_409_without_changes() -> None:
    payload = {
        "student_id": "student-repeat",
        "assessment_id": "msa-repeat",
    }

    create_response = client.post("/attempts", json=payload)

    assert create_response.status_code == 201

    attempt_id = create_response.json()["id"]

    first_submit = client.post(
        f"/attempts/{attempt_id}/submit",
        json={"score": 80},
    )

    assert first_submit.status_code == 200
    assert first_submit.json()["status"] == "submitted"
    assert first_submit.json()["score"] == 80

    before = client.get(f"/attempts/{attempt_id}").json()

    second_submit = client.post(
        f"/attempts/{attempt_id}/submit",
        json={"score": 50},
    )

    assert second_submit.status_code == 409
    assert second_submit.json()["detail"] == "Attempt is already submitted"

    after = client.get(f"/attempts/{attempt_id}").json()

    assert after == before
    assert after["score"] == 80


@pytest.fixture
def attempts_for_filters():
    store.update({
        "attempt-low": Attempt(
            id="attempt-low", student_id="student-01", assessment_id="test-low",
            status="started", score=0,
        ),
        "attempt-middle": Attempt(
            id="attempt-middle", student_id="student-02", assessment_id="test-middle",
            status="submitted", score=75,
        ),
        "attempt-high": Attempt(
            id="attempt-high", student_id="student-01", assessment_id="test-high",
            status="submitted", score=100,
        ),
    })


@pytest.mark.parametrize(("params", "expected_ids"), [
    ({"status": "submitted"}, {"attempt-middle", "attempt-high"}),
    ({"user": "student-01"}, {"attempt-001", "attempt-low", "attempt-high"}),
    ({"user": "student-0"}, set()),
    ({"status": "submitted", "user": "student-01"}, {"attempt-high"}),
    ({"min_score": 75}, {"attempt-middle", "attempt-high"}),
    ({"max_score": 75}, {"attempt-low", "attempt-middle"}),
    ({"min_score": 0, "max_score": 100}, {"attempt-low", "attempt-middle", "attempt-high"}),
    ({"min_score": 75, "max_score": 75}, {"attempt-middle"}),
    ({"status": "submitted", "user": "student-01", "min_score": 80, "max_score": 100}, {"attempt-high"}),
])
def test_collection_filters(attempts_for_filters, params, expected_ids) -> None:
    before = deepcopy(store)
    response = client.get("/attempts", params=params)

    assert response.status_code == 200
    assert {attempt["id"] for attempt in response.json()} == expected_ids
    assert store == before


@pytest.mark.parametrize("params", [
    {"status": "draft"}, {"user": ""}, {"min_score": -1}, {"max_score": 101},
    {"min_score": "abc"}, {"max_score": "10.5"},
])
def test_invalid_query_returns_422(params) -> None:
    assert client.get("/attempts", params=params).status_code == 422


def test_contradictory_score_range_returns_400() -> None:
    response = client.get("/attempts", params={"min_score": 90, "max_score": 20})
    assert response.status_code == 400


def test_patch_changes_only_score() -> None:
    before = client.get("/attempts/attempt-001").json()
    response = client.patch("/attempts/attempt-001", json={"score": 75})

    assert response.status_code == 200
    assert response.json() == {**before, "score": 75}
    assert client.get("/attempts/attempt-001").json() == response.json()


@pytest.mark.parametrize("score", [0, 100])
def test_patch_accepts_score_boundaries(score) -> None:
    response = client.patch("/attempts/attempt-001", json={"score": score})
    assert response.status_code == 200
    assert response.json()["score"] == score


def test_empty_patch_returns_400_without_changes() -> None:
    before = client.get("/attempts/attempt-001").json()
    response = client.patch("/attempts/attempt-001", json={})
    assert response.status_code == 400
    assert client.get("/attempts/attempt-001").json() == before


@pytest.mark.parametrize("payload", [
    {"score": -1}, {"score": 101}, {"score": None}, {"score": "abc"},
    {"score": 10.5}, {"status": "submitted"}, {"score": 50, "student_id": "other"},
])
def test_invalid_patch_returns_422_without_changes(payload) -> None:
    before = client.get("/attempts/attempt-001").json()
    response = client.patch("/attempts/attempt-001", json=payload)
    assert response.status_code == 422
    assert client.get("/attempts/attempt-001").json() == before


def test_patch_submitted_attempt_returns_409_without_changes() -> None:
    submitted = client.post("/attempts/attempt-001/submit", json={"score": 80})
    assert submitted.status_code == 200
    response = client.patch("/attempts/attempt-001", json={"score": 90})
    assert response.status_code == 409
    assert client.get("/attempts/attempt-001").json() == submitted.json()


def test_patch_missing_attempt_returns_404() -> None:
    response = client.patch("/attempts/missing", json={"score": 50})
    assert response.status_code == 404


def test_creation_returns_location_header() -> None:
    response = client.post("/attempts", json={
        "student_id": "student-location", "assessment_id": "test-location",
    })
    assert response.status_code == 201
    assert response.headers["location"] == f"/attempts/{response.json()['id']}"
    fetched = client.get(response.headers["location"])
    assert fetched.status_code == 200
    assert fetched.json() == response.json()


@pytest.mark.parametrize(("path", "expected_status"), [
    ("/health", 200), ("/attempts/missing", 404),
    ("/attempts?status=invalid", 422), ("/attempts?min_score=90&max_score=10", 400),
])
def test_diagnostic_headers_on_success_and_errors(path, expected_status) -> None:
    response = client.get(path, headers={"X-Request-ID": "lab2-check"})
    assert response.status_code == expected_status
    assert response.headers["x-request-id"] == "lab2-check"
    assert float(response.headers["x-process-time-ms"]) >= 0


def test_request_id_is_generated() -> None:
    first = client.get("/health")
    second = client.get("/health")
    first_id = first.headers["x-request-id"]
    assert str(UUID(first_id)) == first_id
    assert first_id != second.headers["x-request-id"]


def test_lab1_lifecycle_after_patch() -> None:
    # PATCH не завершает попытку и не снимает запрет на активный дубликат.
    payload = {"student_id": "student-01", "assessment_id": "msa-test"}
    assert client.patch("/attempts/attempt-001", json={"score": 40}).status_code == 200
    assert client.post("/attempts", json=payload).status_code == 409
    submitted = client.post("/attempts/attempt-001/submit", json={"score": 90})
    assert submitted.status_code == 200
    assert submitted.json()["score"] == 90
    assert submitted.json()["status"] == "submitted"
    assert client.post("/attempts/attempt-001/submit", json={"score": 80}).status_code == 409
    assert client.post("/attempts", json=payload).status_code == 201


def test_openapi_describes_lab2_contract() -> None:
    response = client.get("/openapi.json")
    assert response.status_code == 200
    schema = response.json()
    collection = schema["paths"]["/attempts"]
    assert {parameter["name"] for parameter in collection["get"]["parameters"]} == {
        "status", "user", "min_score", "max_score",
    }
    assert "Location" in collection["post"]["responses"]["201"]["headers"]
    patch = schema["paths"]["/attempts/{attempt_id}"]["patch"]
    assert {"200", "400", "404", "409", "422"} <= patch["responses"].keys()
    assert "AttemptPatch" in schema["components"]["schemas"]
    for operation in (collection["get"], collection["post"], patch):
        for documented in operation["responses"].values():
            assert {"X-Request-ID", "X-Process-Time-ms"} <= documented["headers"].keys()

