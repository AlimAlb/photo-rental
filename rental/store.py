import os
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Annotated

from fastapi import Depends, HTTPException, Request


CATALOG = (
    (1, "Камера Fujifilm X-T30 II", "Беззеркальная камера для фото и видео."),
    (2, "Объектив Fujinon XF 35 mm f/2", "Фикс-объектив для камер Fujifilm X."),
    (3, "Свет Aputure Amaran 60d", "Постоянный свет для предметной и портретной съёмки."),
)
INVENTORY = ((1, 1, "CAM-001"), (2, 1, "CAM-002"), (3, 2, "LENS-001"), (4, 3, "LIGHT-001"))
REQUEST_VIEW = """
    SELECT r.id, r.customer_id, r.catalog_id, r.status, r.created_at,
           l.inventory_id, l.issued_at, l.returned_at
    FROM rental_requests AS r LEFT JOIN loans AS l ON l.request_id = r.id
"""


def database_path() -> Path:
    return Path(os.environ.get("PHOTO_RENTAL_DB", "var/photo-rental.sqlite3"))


@contextmanager
def connect(path: Path):
    # FastAPI may run the dependency and handler in different threads.
    # Each request still owns its connection exclusively.
    with closing(sqlite3.connect(path, timeout=3, isolation_level=None, check_same_thread=False)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        yield db


def get_db(request: Request):
    with connect(request.app.state.database) as db:
        yield db


Database = Annotated[sqlite3.Connection, Depends(get_db)]


@contextmanager
def write(db: sqlite3.Connection):
    db.execute("BEGIN IMMEDIATE")
    try:
        yield
        db.commit()
    except BaseException:
        db.rollback()
        raise


def initialize(path: Path) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    schema = Path(__file__).with_name("schema.sql").read_text(encoding="utf-8")
    with connect(path) as db:
        db.executescript(schema)
        with write(db):
            db.executemany("INSERT OR IGNORE INTO catalog VALUES (?, ?, ?)", CATALOG)
            db.executemany("INSERT OR IGNORE INTO inventory VALUES (?, ?, ?)", INVENTORY)


def catalog(db: sqlite3.Connection) -> list[dict]:
    return [dict(row) for row in db.execute("SELECT id, name, description FROM catalog ORDER BY id")]


def inventory(db: sqlite3.Connection) -> list[dict]:
    rows = db.execute("""
        SELECT id, catalog_id, inventory_number, NOT EXISTS (
            SELECT 1 FROM loans WHERE inventory_id = inventory.id AND returned_at IS NULL
        ) AS available FROM inventory ORDER BY id
    """)
    return [dict(row) for row in rows]


def requests(db: sqlite3.Connection, customer_id: int | None) -> list[dict]:
    if customer_id is None:
        rows = db.execute(REQUEST_VIEW + " ORDER BY r.id")
    else:
        rows = db.execute(REQUEST_VIEW + " WHERE r.customer_id = ? ORDER BY r.id", (customer_id,))
    return [dict(row) for row in rows]


def get_request(db: sqlite3.Connection, request_id: int, customer_id: int | None = None) -> dict:
    if not 0 < request_id <= 2**63 - 1:
        raise HTTPException(404, "Request not found")
    if customer_id is None:
        row = db.execute(REQUEST_VIEW + " WHERE r.id = ?", (request_id,)).fetchone()
    else:
        row = db.execute(REQUEST_VIEW + " WHERE r.id = ? AND r.customer_id = ?", (request_id, customer_id)).fetchone()
    if row is None:
        raise HTTPException(404, "Request not found")
    return dict(row)


def submit(db: sqlite3.Connection, customer_id: int, catalog_id: int) -> dict:
    with write(db):
        if db.execute("SELECT id FROM catalog WHERE id = ?", (catalog_id,)).fetchone() is None:
            raise HTTPException(404, "Catalog item not found")
        cursor = db.execute(
            "INSERT INTO rental_requests (customer_id, catalog_id) VALUES (?, ?)", (customer_id, catalog_id),
        )
        result = get_request(db, cursor.lastrowid)
    return result


def require_status(row: dict, expected: str) -> None:
    if row["status"] != expected:
        raise HTTPException(409, "Request state does not allow this action")


def review(db: sqlite3.Connection, request_id: int, decision: str) -> dict:
    with write(db):
        require_status(get_request(db, request_id), "submitted")
        status = "approved" if decision == "approve" else "rejected"
        db.execute("UPDATE rental_requests SET status = ? WHERE id = ?", (status, request_id))
        result = get_request(db, request_id)
    return result


def issue(db: sqlite3.Connection, request_id: int, inventory_id: int) -> dict:
    with write(db):
        request = get_request(db, request_id)
        require_status(request, "approved")
        item = db.execute("SELECT catalog_id FROM inventory WHERE id = ?", (inventory_id,)).fetchone()
        if item is None:
            raise HTTPException(404, "Inventory item not found")
        if item["catalog_id"] != request["catalog_id"]:
            raise HTTPException(409, "Inventory item does not match the request")
        active = db.execute(
            "SELECT 1 FROM loans WHERE inventory_id = ? AND returned_at IS NULL", (inventory_id,),
        ).fetchone()
        if active:
            raise HTTPException(409, "Inventory item already issued")
        db.execute("INSERT INTO loans (request_id, inventory_id) VALUES (?, ?)", (request_id, inventory_id))
        db.execute("UPDATE rental_requests SET status = 'issued' WHERE id = ?", (request_id,))
        result = get_request(db, request_id)
    return result


def accept_return(db: sqlite3.Connection, request_id: int) -> dict:
    with write(db):
        require_status(get_request(db, request_id), "issued")
        cursor = db.execute(
            "UPDATE loans SET returned_at = CURRENT_TIMESTAMP WHERE request_id = ? AND returned_at IS NULL",
            (request_id,),
        )
        if cursor.rowcount != 1:
            raise HTTPException(409, "Request has no active loan")
        db.execute("UPDATE rental_requests SET status = 'returned' WHERE id = ?", (request_id,))
        result = get_request(db, request_id)
    return result
