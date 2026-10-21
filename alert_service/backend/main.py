import os
from time import perf_counter
from typing import Literal, Optional
from uuid import uuid4

from fastapi import FastAPI, HTTPException, status, Query, Response, Request
from pydantic import BaseModel, Field

SERVICE_NAME = os.getenv("SERVICE_NAME", "maintenance-alert-service")
SERVICE_VERSION = os.getenv("SERVICE_VERSION", "0.1.0")
app = FastAPI(title=SERVICE_NAME, version=SERVICE_VERSION)


class AlertCreate(BaseModel):
    alert_code: str = Field(min_length=1)                   # Код угрозы
    description: str = Field(min_length=2, max_length=40)   # Описание угрозы
    severity: Literal["warning", "critical"]                # Уровень угрозы

class AlertPatch(BaseModel):
    description: Optional[str] = Field(
        default=None,
        min_length=2,
        max_length=40,
    )
    severity: Optional[Literal["warning", "critical"]] = None
    status: Optional[Literal["open", "acknowledged"]] = None

class Alert(AlertCreate):
    id: str
    status: Literal["open", "acknowledged"] = "open"


store: dict[str, Alert] = {
    "alert-001": Alert(
        id="alert-001",
        alert_code="press-07",
        description="TEMP_HIGH",
        severity="critical",
    )
}


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": SERVICE_NAME, "version": SERVICE_VERSION}


@app.get("/alerts", response_model=list[Alert], tags=["alerts"])
def list_alerts(
    alert_code: Optional[str] = Query(None, min_length=1),
    desc: Optional[str] = Query(
        None,
        alias="description",
        min_length=2,
        max_length=40,
    ),
    status: Optional[Literal["open", "acknowledged"]] = Query(None),
) -> list[Alert]:
    all_alerts = list(store.values())

    # Собираем переданные фильтры.
    filters: list[tuple[str, str]] = []

    if alert_code is not None:
        filters.append(("alert_code", alert_code))
    if desc is not None:
        filters.append(("description", desc))
    if status is not None:
        filters.append(("status", status))
    if not filters:
        return all_alerts

    # Применяем все фильтры одновременно.
    alerts = all_alerts

    for field, value in filters:
        alerts = [
            alert
            for alert in alerts
            if getattr(alert, field) == value
        ]

    if not alerts:
        # Проверяем, существует ли совпадение
        # для каждого фильтра по отдельности.
        individual_matches = all(
            any(
                getattr(alert, field) == value
                for alert in all_alerts
            )
            for field, value in filters
        )

        # Если фильтры по отдельности подходят,
        # но вместе не дают результатов, это конфликт.
        if len(filters) > 1 and individual_matches:
            raise HTTPException(
                status_code=400,
                detail="Filters are contradictory",
            )

        raise HTTPException(
            status_code=404,
            detail="Alerts not found",
        )

    return alerts


@app.get("/alerts/{alert_id}", response_model=Alert)
def get_alert(alert_id: str) -> Alert:
    if alert_id not in store:
        raise HTTPException(status_code=404, detail="Alert not found")
    return store[alert_id]

@app.post("/alerts/delete_alert/{alert_id}", status_code=status.HTTP_200_OK)
def delete_alert(alert_id: str) -> None:
    if alert_id not in store:
        raise HTTPException(status_code=404, detail=f"Alert {alert_id} not found")

    del store[alert_id]

@app.patch("/alerts/{alert_id}", response_model=Alert)
def patch_alert(alert_id: str, payload: AlertPatch) -> Alert:
    if not alert_id:
        raise HTTPException(
            status_code=422,
            detail="Empty alert id"
        )

    alert = store.get(alert_id)

    if alert is None:
        raise HTTPException(
            status_code=404,
            detail=f"Alert {alert_id} not found",
        )

    changes = payload.model_dump(exclude_unset=True)

    if not changes:
        raise HTTPException(
            status_code=400,
            detail="At least one field is required",
        )

    if (alert.status == "acknowledged" and changes.get("status") == "open"):
        raise HTTPException(
            status_code=409,
            detail="Cannot reopen an acknowledged alert",
        )

    updated = alert.model_copy(update=changes)
    if updated == store[alert_id]:
        raise HTTPException(
            status_code=409,
            detail="Current alert and updated are equal"
        )

    store[alert_id] = updated
    return updated

"""
Создаём тревогу, попытка создания дубликата кидает 422
"""
@app.post("/alerts",response_model=Alert, status_code=status.HTTP_201_CREATED)
def create_alert(payload: AlertCreate,
                 response: Response) -> Alert:
    for alert in store.values():
        if (alert.alert_code == payload.alert_code
            and alert.description == payload.description
            and alert.status == "open"):
            raise HTTPException(
                status_code=409,
                detail="Open alert with this code already exists",
            )

    alert_id = str(uuid4())
    alert = Alert(
        id=alert_id,
        alert_code=payload.alert_code,
        description=payload.description,
        severity=payload.severity,
        status="open",
    )

    store[alert_id] = alert
    response.headers["Location"] = f"/alerts/{alert.id}"
    return alert


"""
Подтверждаем запущенную тревогу, повторный запуск кидает 409
"""
@app.post("/alerts/{alert_id}/acknowledge", response_model=Alert)
def acknowledge_alert(alert_id: str) -> Alert:
    if alert_id not in store:
        raise HTTPException(
            status_code=404,
            detail=f"Alert with {alert_id} code not found"
        )

    alert = store[alert_id]
    if alert.status == "acknowledged":
        raise HTTPException(
            status_code=409,
            detail=f"Alert {alert_id} is already acknowledged"
        )

    alert.status = "acknowledged"
    return alert

@app.middleware("http")
async def add_diagnostic_headers(request: Request, call_next):
    request_id = request.headers.get("X-Request-ID", str(uuid4()))
    started = perf_counter()
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    response.headers["X-Process-Time-ms"] = (f"{(perf_counter() - started) * 1000:.2f}")
    return response
# END
