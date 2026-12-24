"""Design factor D+ : an API that follows common RESTful design rules.

Rules applied (see docs/DESIGN_RULES.md for the full mapping):
  R1  resource-oriented, plural-noun URIs, no verbs in paths (/books, /orders/{orderId})
  R2  HTTP methods used for their RFC 9110 semantics (GET reads, POST creates, PATCH updates)
  R3  meaningful status codes (200, 201 + Location, 404, 409, 422)
  R4  RFC 9457 problem+json error bodies with actionable `detail` and extension members
  R5  consistent camelCase naming, self-explanatory parameter names, natural units (price in EUR)
  R6  typed request bodies with constraints (enums, minimum values)
  R7  hypermedia links (_links) and cursor pagination with a `next` link
No human-readable documentation is written here on purpose: the documentation
factor (Doc+/Doc-) is applied to the generated OpenAPI document in docs.py.
"""
from __future__ import annotations

from typing import List, Literal, Optional

from fastapi import APIRouter, FastAPI, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from ..domain import DomainError, Store

PROBLEM_BASE = "https://bookstore.example/problems/"
STATUS_BY_KIND = {"not_found": 404, "out_of_stock": 409, "invalid_transition": 409,
                  "conflict": 409, "validation": 422}
TITLE_BY_KIND = {"not_found": "Resource not found", "out_of_stock": "Insufficient stock",
                 "invalid_transition": "Invalid status transition", "conflict": "Conflict",
                 "validation": "Validation failed"}


# ----------------------------------------------------------------- schemas
Genre = Literal["science-fiction", "classic", "mystery", "non-fiction"]

class NewCustomer(BaseModel):
    name: str = Field(min_length=1)
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+$")


class OrderLine(BaseModel):
    bookId: int = Field(ge=1)
    quantity: int = Field(ge=1)


class NewOrder(BaseModel):
    customerId: int = Field(ge=1)
    items: List[OrderLine] = Field(min_length=1)


class OrderUpdate(BaseModel):
    status: Literal["paid", "shipped", "cancelled"]


# ------------------------------------------------------------ representations
def book_repr(b) -> dict:
    return {"id": b.id, "title": b.title, "author": b.author, "genre": b.genre,
            "price": b.price, "currency": "EUR", "stock": b.stock, "isbn": b.isbn,
            "_links": {"self": f"/books/{b.id}"}}


def customer_repr(c) -> dict:
    return {"id": c.id, "name": c.name, "email": c.email,
            "_links": {"self": f"/customers/{c.id}", "orders": f"/customers/{c.id}/orders"}}


def order_repr(o, store: Store) -> dict:
    links = {"self": f"/orders/{o.id}", "customer": f"/customers/{o.customer_id}"}
    if o.status in ("pending", "paid"):
        links["cancel"] = {"href": f"/orders/{o.id}", "method": "PATCH", "body": {"status": "cancelled"}}
    if o.status == "pending":
        links["pay"] = {"href": f"/orders/{o.id}", "method": "PATCH", "body": {"status": "paid"}}
    return {"id": o.id, "customerId": o.customer_id, "status": o.status,
            "items": [{"bookId": b, "title": store.books[b].title, "quantity": q} for b, q in o.items],
            "total": o.total(store), "currency": "EUR", "_links": links}


def problem(kind: str, detail: str, request: Request, **extra) -> JSONResponse:
    status = STATUS_BY_KIND.get(kind, 400)
    body = {"type": PROBLEM_BASE + kind.replace("_", "-"), "title": TITLE_BY_KIND.get(kind, "Bad request"),
            "status": status, "detail": detail, "instance": str(request.url.path), **extra}
    return JSONResponse(body, status_code=status, media_type="application/problem+json")


# ------------------------------------------------------------------ router
def build(app: FastAPI, store_ref) -> None:
    r = APIRouter()

    @app.exception_handler(DomainError)
    async def _domain(request: Request, exc: DomainError):
        return problem(exc.kind, exc.message, request, **exc.extra)

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError):
        errors = [{"field": ".".join(str(p) for p in e["loc"] if p != "body"), "message": e["msg"]}
                  for e in exc.errors()]
        return problem("validation", "The request is invalid; see `errors` for each field.", request,
                       errors=errors)

    @r.get("/books")
    def list_books(q: Optional[str] = None, author: Optional[str] = None, genre: Optional[Genre] = None,
                   limit: int = Query(5, ge=1, le=50), cursor: int = Query(0, ge=0)):
        s = store_ref()
        found = s.search_books(q, author, genre)
        page = found[cursor:cursor + limit]
        nxt = cursor + limit if cursor + limit < len(found) else None
        params = "&".join(f"{k}={v}" for k, v in (("q", q), ("author", author), ("genre", genre)) if v)
        return {"items": [book_repr(b) for b in page], "totalCount": len(found),
                "nextCursor": nxt,
                "_links": {"next": (f"/books?{params + '&' if params else ''}limit={limit}&cursor={nxt}"
                                    if nxt is not None else None)}}

    @r.get("/books/{bookId}")
    def get_book(bookId: int):
        return book_repr(store_ref().get_book(bookId))

    @r.get("/customers")
    def list_customers(email: Optional[str] = None, name: Optional[str] = None):
        return {"items": [customer_repr(c) for c in store_ref().find_customers(email, name)]}

    @r.post("/customers", status_code=201)
    def create_customer(body: NewCustomer, response: Response):
        c = store_ref().create_customer(body.name, body.email)
        response.headers["Location"] = f"/customers/{c.id}"
        return customer_repr(c)

    @r.get("/customers/{customerId}")
    def get_customer(customerId: int):
        return customer_repr(store_ref().get_customer(customerId))

    @r.get("/customers/{customerId}/orders")
    def list_customer_orders(customerId: int):
        s = store_ref()
        return {"items": [order_repr(o, s) for o in s.orders_of(customerId)]}

    @r.post("/orders", status_code=201)
    def create_order(body: NewOrder, response: Response):
        s = store_ref()
        o = s.create_order(body.customerId, [(i.bookId, i.quantity) for i in body.items])
        response.headers["Location"] = f"/orders/{o.id}"
        return order_repr(o, s)

    @r.get("/orders/{orderId}")
    def get_order(orderId: int):
        s = store_ref()
        return order_repr(s.get_order(orderId), s)

    @r.patch("/orders/{orderId}")
    def update_order(orderId: int, body: OrderUpdate):
        s = store_ref()
        return order_repr(s.set_order_status(orderId, body.status), s)

    app.include_router(r)
