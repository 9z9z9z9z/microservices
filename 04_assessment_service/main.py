import os
from time import perf_counter
from typing import Literal
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field, field_validator

SERVICE_NAME = os.getenv("SERVICE_NAME", "assessment-service")
SERVICE_VERSION = os.getenv("SERVICE_VERSION", "0.1.0")
app = FastAPI(title=SERVICE_NAME, version=SERVICE_VERSION)

AttemptStatus = Literal["started", "submitted"]
DIAGNOSTIC_HEADERS = {
    "X-Request-ID": {
        "description": "Идентификатор клиента или сгенерированный UUID.",
        "schema": {"type": "string"},
    },
    "X-Process-Time-ms": {
        "description": "Время обработки запроса в миллисекундах.",
        "schema": {"type": "number", "minimum": 0},
    },
}


def documented_responses(descriptions: dict[int, str]) -> dict:
    """Описание заголовков middleware и статусов для OpenAPI."""
    responses = {
        code: {"description": description, "headers": dict(DIAGNOSTIC_HEADERS)}
        for code, description in descriptions.items()
    }
    if 201 in responses:
        responses[201]["headers"]["Location"] = {
            "description": "Относительный URI созданной попытки.",
            "schema": {"type": "string"},
        }
    return responses


@app.middleware("http")
async def add_diagnostic_headers(request: Request, call_next):
    request_id = request.headers.get("X-Request-ID")
    if request_id is None:
        request_id = str(uuid4())
    started = perf_counter()
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Process-Time-ms"] = f"{(perf_counter() - started) * 1000:.2f}"
    return response


class AttemptCreate(BaseModel):
    student_id: str = Field(min_length=1)
    assessment_id: str = Field(min_length=1)


class Attempt(AttemptCreate):
    id: str
    status: AttemptStatus = "started"
    score: int | None = Field(default=None, ge=0, le=100)


class Submission(BaseModel):
    score: int = Field(ge=0, le=100)


class AttemptPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    score: int | None = Field(default=None, ge=0, le=100)

    @field_validator("score")
    @classmethod
    def score_must_not_be_null(cls, value: int | None) -> int:
        # Пропущенное поле допускается; явно переданный null — неверный балл.
        if value is None:
            raise ValueError("score must not be null")
        return value


store: dict[str, Attempt] = {
    "attempt-001": Attempt(id="attempt-001", student_id="student-01", assessment_id="msa-test")
}

@app.get("/health", tags=["health"], responses=documented_responses({200: "Сервис доступен"}))
def health() -> dict[str, str]:
    return {"status": "ok", "service": SERVICE_NAME, "version": SERVICE_VERSION}


@app.get(
    "/attempts", response_model=list[Attempt], tags=["attempts"],
    responses=documented_responses({200: "Список попыток", 400: "Противоречивый диапазон", 422: "Ошибка валидации"}),
)
def list_attempts(
    attempt_status: AttemptStatus | None = Query(default=None, alias="status"),
    user: str | None = Query(default=None, min_length=1, description="Точное значение student_id"),
    min_score: int | None = Query(default=None, ge=0, le=100),
    max_score: int | None = Query(default=None, ge=0, le=100),
) -> list[Attempt]:
    if min_score is not None and max_score is not None and min_score > max_score:
        raise HTTPException(status_code=400, detail="min_score must not exceed max_score")
    attempts = list(store.values())
    if attempt_status is not None:
        attempts = [attempt for attempt in attempts if attempt.status == attempt_status]
    if user is not None:
        attempts = [attempt for attempt in attempts if attempt.student_id == user]
    if min_score is not None:
        attempts = [attempt for attempt in attempts if attempt.score is not None and attempt.score >= min_score]
    if max_score is not None:
        attempts = [attempt for attempt in attempts if attempt.score is not None and attempt.score <= max_score]
    return attempts


@app.get(
    "/attempts/{attempt_id}", response_model=Attempt, tags=["attempts"],
    responses=documented_responses({200: "Попытка найдена", 404: "Попытка не найдена", 422: "Ошибка валидации"}),
)
def get_attempt(attempt_id: str) -> Attempt:
    if attempt_id not in store:
        raise HTTPException(status_code=404, detail="Attempt not found")
    return store[attempt_id]


@app.post(
    "/attempts", response_model=Attempt, status_code=status.HTTP_201_CREATED, tags=["attempts"],
    responses=documented_responses({201: "Попытка создана", 409: "Активная попытка уже существует", 422: "Ошибка валидации"}),
)
def create_attempt(payload: AttemptCreate, response: Response) -> Attempt:
    for current_attempt in store.values():
        if (
            current_attempt.student_id == payload.student_id
            and current_attempt.assessment_id == payload.assessment_id
            and current_attempt.status == "started"
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Started attempt already exists",
            )

    attempt = Attempt(
        id=str(uuid4()),
        student_id=payload.student_id,
        assessment_id=payload.assessment_id,
        status="started",
        score=None,
    )

    store[attempt.id] = attempt
    response.headers["Location"] = f"/attempts/{attempt.id}"
    return attempt


@app.patch(
    "/attempts/{attempt_id}", response_model=Attempt, tags=["attempts"],
    responses=documented_responses({
        200: "Балл обновлён", 400: "Не переданы поля для изменения",
        404: "Попытка не найдена", 409: "Попытка уже сдана", 422: "Ошибка валидации",
    }),
)
def patch_attempt(attempt_id: str, payload: AttemptPatch) -> Attempt:
    attempt = store.get(attempt_id)
    if attempt is None:
        raise HTTPException(status_code=404, detail="Attempt not found")
    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(status_code=400, detail="At least one field is required")
    if attempt.status != "started":
        raise HTTPException(status_code=409, detail="Submitted attempt cannot be edited")
    updated = attempt.model_copy(update=changes)
    store[attempt_id] = updated
    return updated


@app.post(
    "/attempts/{attempt_id}/submit", response_model=Attempt, tags=["attempts"],
    responses=documented_responses({200: "Попытка сдана", 404: "Попытка не найдена", 409: "Повторная сдача", 422: "Ошибка валидации"}),
)
def submit_attempt(attempt_id: str, payload: Submission) -> Attempt:
    attempt = store.get(attempt_id)
    score = payload.score

    if attempt is None:
        raise HTTPException(status_code=404, detail="Attempt not found")
    if attempt.status == "submitted":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Attempt is already submitted",
        )
    submitted = attempt.model_copy(update={"status": "submitted", "score": score})
    store[attempt_id] = submitted
    return submitted