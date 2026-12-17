import sqlite3
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Literal

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from rental import accounts, store


class CatalogItem(BaseModel):
    id: int
    name: str
    description: str


class InventoryItem(BaseModel):
    id: int
    catalog_id: int
    inventory_number: str
    available: bool


class RentalRequest(BaseModel):
    id: int
    customer_id: int
    catalog_id: int
    status: Literal["submitted", "approved", "rejected", "issued", "returned"]
    created_at: str
    inventory_id: int | None
    issued_at: str | None
    returned_at: str | None


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Login(Input):
    username: str = Field(min_length=1, max_length=64)
    password: SecretStr = Field(min_length=1, max_length=256)


class Session(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int


Identifier = Annotated[int, Field(gt=0, le=2**63 - 1, strict=True)]


class SubmitRequest(Input):
    catalog_id: Identifier


class ReviewRequest(Input):
    decision: Literal["approve", "reject"]


class IssueRequest(Input):
    inventory_id: Identifier


def create_app(database: Path | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        path = database if database is not None else store.database_path()
        store.initialize(path)
        app.state.database = path
        yield

    app = FastAPI(title="Фотопрокат", version="0.2.0", lifespan=lifespan)

    @app.middleware("http")
    async def response_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid_input(request: Request, exc: RequestValidationError):
        return JSONResponse({"detail": "Invalid request"}, status_code=422)

    @app.exception_handler(sqlite3.OperationalError)
    async def database_unavailable(request: Request, exc: sqlite3.OperationalError):
        code = getattr(exc, "sqlite_errorcode", 0) & 255
        if code in {sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED}:
            return JSONResponse({"detail": "Storage temporarily busy"}, status_code=503)
        raise exc

    @app.get("/catalog", response_model=list[CatalogItem], summary="Просмотреть каталог")
    def get_catalog(db: store.Database):
        return store.catalog(db)

    @app.post("/sessions", response_model=Session, summary="Начать сессию")
    def start_session(login: Login, db: store.Database):
        token = accounts.login(db, login.username, login.password.get_secret_value())
        return Session(access_token=token, expires_in=accounts.SESSION_SECONDS)

    @app.delete("/sessions/current", status_code=204, summary="Завершить сессию")
    def end_session(db: store.Database, actor: accounts.CurrentActor):
        accounts.end_session(db, actor.session_digest)
        return Response(status_code=204)

    @app.get("/inventory", response_model=list[InventoryItem], summary="Проверить экземпляры")
    def get_inventory(db: store.Database, staff: accounts.Staff):
        return store.inventory(db)

    @app.post("/requests", response_model=RentalRequest, status_code=201, summary="Подать заявку")
    def submit(form: SubmitRequest, db: store.Database, customer: accounts.Customer):
        return store.submit(db, customer.id, form.catalog_id)

    @app.get("/requests", response_model=list[RentalRequest], summary="Просмотреть заявки")
    def list_requests(db: store.Database, actor: accounts.CurrentActor):
        return store.requests(db, actor.customer_scope)

    @app.get("/requests/{request_id}", response_model=RentalRequest, summary="Открыть заявку")
    def get_request(request_id: int, db: store.Database, actor: accounts.CurrentActor):
        return store.get_request(db, request_id, actor.customer_scope)

    @app.post("/requests/{request_id}/decision", response_model=RentalRequest, summary="Рассмотреть заявку")
    def review(request_id: int, form: ReviewRequest, db: store.Database, staff: accounts.Staff):
        return store.review(db, request_id, form.decision)

    @app.post("/requests/{request_id}/issue", response_model=RentalRequest, summary="Оформить выдачу")
    def issue(request_id: int, form: IssueRequest, db: store.Database, staff: accounts.Staff):
        return store.issue(db, request_id, form.inventory_id)

    @app.post("/requests/{request_id}/return", response_model=RentalRequest, summary="Принять возврат")
    def return_item(request_id: int, db: store.Database, staff: accounts.Staff):
        return store.accept_return(db, request_id)

    return app


app = create_app()
