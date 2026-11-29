import os
from datetime import date
from typing import Annotated

import uvicorn
from fastapi import FastAPI, HTTPException, Path, Query, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, StringConstraints
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import service

UINT64_MAX = 2**64 - 1
EntityId = Annotated[int, Path(ge=1, le=UINT64_MAX)]
BodyId = Annotated[int, Field(strict=True, ge=1, le=UINT64_MAX)]
Counter = Annotated[int, Field(strict=True, ge=0, le=2**32 - 1)]
PageValue = Annotated[int, Query(ge=0, le=UINT64_MAX)]
NonEmpty = Annotated[str, StringConstraints(min_length=1)]

app = FastAPI(title="ЭнергоСбыт")


class UserPatch(BaseModel):
    fio: NonEmpty | None = None
    phone: NonEmpty | None = None


class Reading(BaseModel):
    user_id: BodyId
    gauge_id: BodyId
    tariff_id: BodyId
    reading_date: str
    day_kw: Counter
    night_kw: Counter


class Gauge(BaseModel):
    gauge_id: BodyId


def invalid(name, kind):
    return HTTPException(status_code=400, detail=f'invalid "{name}" {kind}')


@app.exception_handler(service.NotFound)
async def not_found(request, error):
    return JSONResponse(status_code=404, content={"message": "Not found"})


@app.exception_handler(StarletteHTTPException)
async def http_error(request, error):
    return JSONResponse(status_code=error.status_code, content={"message": error.detail})


@app.exception_handler(RequestValidationError)
async def validation_error(request, error):
    source, *location = error.errors()[0]["loc"]
    name = location[0] if location and type(location[0]) is str else "body"
    failure = invalid(name, "field" if source == "body" else "parameter")
    return await http_error(request, failure)


def parse_date(value, name, kind="parameter"):
    if value:
        try:
            result = date.fromisoformat(value)
            if result.isoformat() == value:
                return result
        except ValueError:
            pass
    raise invalid(name, kind)


@app.get("/ping")
def ping():
    return Response()


@app.get("/users/{user_id}")
def get_user(user_id: EntityId):
    return service.get_user(user_id)


@app.patch("/users/{user_id}", status_code=204)
def update_user(user_id: EntityId, patch: UserPatch):
    changes = patch.model_dump(exclude_unset=True)
    if not changes:
        raise invalid("fio", "field")
    for field, value in changes.items():
        if value is None or not value.strip():
            raise invalid(field, "field")

    service.update_user(user_id, changes)
    return Response(status_code=204)


@app.get("/realty/{realty_id}")
def get_realty(realty_id: EntityId):
    return service.get_realty(realty_id)


@app.post("/realty/{realty_id}/readings", status_code=201)
def add_reading(realty_id: EntityId, reading: Reading):
    reading_date = parse_date(reading.reading_date, "reading_date", "field")
    if not service.MIN_READING_DATE <= reading_date <= service.MAX_READING_DATE:
        raise invalid("reading_date", "field")

    service.add_reading(realty_id, reading_date, reading.model_dump())
    return Response(status_code=201)


@app.get("/realty/{realty_id}/readings")
def list_readings(realty_id: EntityId, date_from: str = "", date_to: str = ""):
    start = parse_date(date_from, "date_from")
    end = parse_date(date_to, "date_to")
    if start > end:
        raise invalid("date_from", "parameter")

    return service.list_readings(realty_id, start, end)


@app.get("/realty/{realty_id}/invoices")
def list_invoices(realty_id: EntityId, limit: PageValue = 10, offset: PageValue = 0):
    return service.list_invoices(realty_id, limit, offset)


@app.get("/tariffs")
def get_tariff(on: Annotated[str, Query(alias="date")] = ""):
    return service.get_tariff(parse_date(on, "date"))


@app.post("/realty/{realty_id}/gauges", status_code=201)
def install_gauge(realty_id: EntityId, gauge: Gauge):
    service.install_gauge(realty_id, gauge.gauge_id)
    return Response(status_code=201)


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ["APP_PORT"]))
