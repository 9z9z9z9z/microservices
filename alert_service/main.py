import os
from typing import Literal
from uuid import uuid4

from fastapi import FastAPI, HTTPException, status
from pydantic import BaseModel, Field

SERVICE_NAME = os.getenv("SERVICE_NAME", "maintenance-alert-service")
SERVICE_VERSION = os.getenv("SERVICE_VERSION", "0.1.0")
app = FastAPI(title=SERVICE_NAME, version=SERVICE_VERSION)


class AlertCreate(BaseModel):
    equipment_id: str = Field(min_length=1)
    code: str = Field(min_length=2, max_length=40)
    severity: Literal["warning", "critical"]


class Alert(AlertCreate):
    id: str
    status: Literal["open", "acknowledged"] = "open"


store: dict[str, Alert] = {
    "alert-001": Alert(id="alert-001", equipment_id="press-07", code="TEMP_HIGH", severity="critical")
}


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": SERVICE_NAME, "version": SERVICE_VERSION}


@app.get("/alerts", response_model=list[Alert])
def list_alerts() -> list[Alert]:
    return list(store.values())


@app.get("/alerts/{alert_id}", response_model=Alert)
def get_alert(alert_id: str) -> Alert:
    if alert_id not in store:
        raise HTTPException(status_code=404, detail="Alert not found")
    return store[alert_id]


@app.post("/alerts", response_model=Alert, status_code=status.HTTP_201_CREATED)
def create_alert(payload: AlertCreate) -> Alert:
    # TODO: создать тревогу; не создавать дубликат открытой пары equipment_id + code.
    
    raise HTTPException(status_code=501, detail="Implement create_alert")


@app.post("/alerts/{alert_id}/acknowledge", response_model=Alert)
def acknowledge_alert(alert_id: str) -> Alert:
    # TODO: подтвердить open-тревогу; повторное подтверждение вернуть как 409.
    raise HTTPException(status_code=501, detail="Implement acknowledge_alert")

