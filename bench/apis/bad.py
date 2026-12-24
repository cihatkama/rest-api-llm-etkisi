"""Design factor D- : the same functionality behind an RPC-style, rule-violating interface.

Violations (deliberate, each mirrors a rule in good.py and docs/DESIGN_RULES.md):
  V1  verbs in URIs, mixed casing (/api/getBookList, /api/fetchBk, /api/cust_lookup, /api/OrderInfo)
  V2  every operation is POST, including pure reads (tunnelling through POST)
  V3  always HTTP 200, even for errors
  V4  errors are numeric codes in an envelope {"c": 2, "res": null} with no message
  V5  cryptic, inconsistent field names (bid, cid, em, nm, q1, a, g, st, BkId, ttl, prc)
      and implicit units/encodings (price in cents, status as magic numbers,
      order lines as a "bookId:qty,bookId:qty" string)
  V6  untyped/loosely typed inputs (strings where numbers or lists are expected)
  V7  no links; page-number pagination with only a `more` flag
These patterns are all observed in real APIs (cf. Palma et al., ICSOC 2015;
Bogner et al., EMSE 2023). Business logic is identical to D+ (shared Store).
"""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from ..domain import DomainError, Store

CODE_BY_KIND = {"not_found": 1, "out_of_stock": 2, "invalid_transition": 3, "conflict": 4, "validation": 5}
ST_CODES = {"pending": 0, "paid": 1, "shipped": 2, "cancelled": 3}
ST_NAMES = {v: k for k, v in ST_CODES.items()}
PAGE = 5


class BookListReq(BaseModel):
    q1: Optional[str] = None
    a: Optional[str] = None
    g: Optional[str] = None
    pg: Optional[int] = 1


class BkReq(BaseModel):
    bid: int


class CustLookupReq(BaseModel):
    em: str


class AddCustReq(BaseModel):
    nm: str
    em: str


class DoOrderReq(BaseModel):
    cid: int
    bk: str


class OrdReq(BaseModel):
    oid: int


class UpdOrdReq(BaseModel):
    oid: int
    st: int


class CustOrdersReq(BaseModel):
    cust: int


def ok(res, **extra) -> JSONResponse:
    return JSONResponse({"c": 0, "res": res, **extra}, status_code=200)


def bk(b) -> dict:
    return {"BkId": b.id, "ttl": b.title, "auth": b.author, "g": b.genre,
            "prc": int(round(b.price * 100)), "qty_avail": b.stock, "isbn_13": b.isbn}


def cu(c) -> dict:
    return {"cust_id": c.id, "NM": c.name, "em": c.email}


def od(o, s: Store) -> dict:
    return {"oid": o.id, "cust": o.customer_id, "st": ST_CODES[o.status],
            "lines": ",".join(f"{b}:{q}" for b, q in o.items),
            "amt": int(round(o.total(s) * 100))}


def parse_lines(text: str) -> list:
    items = []
    for part in text.split(","):
        part = part.strip()
        if not part:
            continue
        b, q = part.split(":")
        items.append((int(b), int(q)))
    return items


def build(app: FastAPI, store_ref) -> None:
    r = APIRouter(prefix="/api")

    @app.exception_handler(DomainError)
    async def _domain(request: Request, exc: DomainError):
        return JSONResponse({"c": CODE_BY_KIND.get(exc.kind, 9), "res": None}, status_code=200)

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError):
        return JSONResponse({"c": 5, "res": None}, status_code=200)

    @r.post("/getBookList")
    def get_book_list(body: BookListReq):
        found = store_ref().search_books(body.q1, body.a, body.g)
        pg = max(body.pg or 1, 1)
        chunk = found[(pg - 1) * PAGE: pg * PAGE]
        return ok([bk(b) for b in chunk], more=pg * PAGE < len(found))

    @r.post("/fetchBk")
    def fetch_bk(body: BkReq):
        return ok(bk(store_ref().get_book(body.bid)))

    @r.post("/cust_lookup")
    def cust_lookup(body: CustLookupReq):
        return ok([cu(c) for c in store_ref().find_customers(email=body.em)])

    @r.post("/addCustomer")
    def add_customer(body: AddCustReq):
        return ok(cu(store_ref().create_customer(body.nm, body.em)))

    @r.post("/doOrder")
    def do_order(body: DoOrderReq):
        s = store_ref()
        try:
            items = parse_lines(body.bk)
        except ValueError:
            raise DomainError("validation", "bad lines")
        return ok(od(s.create_order(body.cid, items), s))

    @r.post("/OrderInfo")
    def order_info(body: OrdReq):
        s = store_ref()
        return ok(od(s.get_order(body.oid), s))

    @r.post("/updOrd")
    def upd_ord(body: UpdOrdReq):
        s = store_ref()
        if body.st not in ST_NAMES:
            raise DomainError("validation", "bad st")
        return ok(od(s.set_order_status(body.oid, ST_NAMES[body.st]), s))

    @r.post("/listOrdersForCust")
    def list_orders_for_cust(body: CustOrdersReq):
        s = store_ref()
        return ok([od(o, s) for o in s.orders_of(body.cust)])

    app.include_router(r)
