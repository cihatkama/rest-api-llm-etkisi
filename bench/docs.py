"""Documentation factor (Doc+ / Doc-), applied to the generated OpenAPI document.

Doc- : every human-readable text is removed (summary, description, titles,
       examples). Only names, types and `required` remain, i.e. what the design
       itself communicates.
Doc+ : operation summaries/descriptions, parameter and property descriptions and
       examples are added. For the D- design, Doc+ also explains the implicit
       conventions (cents, status codes, line encoding, error codes), so that a
       well-documented bad design is *informationally complete*: every task is
       solvable from the documentation alone. This keeps the 2x2 design fair.
"""
from __future__ import annotations

import copy

GOOD_DOCS = {
    ("get", "/books"): {
        "summary": "Search the book catalog",
        "description": "Returns books matching all given filters, paginated. Use `_links.next` "
                       "(or `cursor=nextCursor`) to fetch the next page; `nextCursor` is null on the last page. "
                       "Prices are in EUR.",
        "params": {"q": "Free text matched against title and author (case-insensitive). Example: `dune`.",
                   "author": "Filter by author name (substring, case-insensitive).",
                   "genre": "Exact genre: science-fiction, classic, mystery or non-fiction.",
                   "limit": "Page size (1-50, default 5).",
                   "cursor": "Offset of the first item; use the `nextCursor` value from the previous page."},
    },
    ("get", "/books/{bookId}"): {
        "summary": "Get one book",
        "description": "Returns a book including its current `stock`. 404 problem+json if it does not exist.",
        "params": {"bookId": "Numeric book id, e.g. 1."},
    },
    ("get", "/customers"): {
        "summary": "Find customers",
        "description": "Returns customers matching the filters. Use `email` to resolve a customer's id.",
        "params": {"email": "Exact email address (case-insensitive).", "name": "Substring of the name."},
    },
    ("post", "/customers"): {
        "summary": "Register a customer",
        "description": "Creates a customer and returns it with 201 and a Location header. "
                       "409 problem+json if the email is already registered; 422 on invalid input.",
        "body": {"name": "Full name, e.g. 'Elif Demir'.", "email": "Unique email address."},
    },
    ("get", "/customers/{customerId}"): {
        "summary": "Get one customer",
        "description": "Returns a customer with a link to their orders.",
        "params": {"customerId": "Numeric customer id."},
    },
    ("get", "/customers/{customerId}/orders"): {
        "summary": "List a customer's orders",
        "description": "Returns all orders of the customer, oldest first (the last item is the most recent).",
        "params": {"customerId": "Numeric customer id."},
    },
    ("post", "/orders"): {
        "summary": "Place an order",
        "description": "Creates a `pending` order and reserves stock. Returns 201. If a book does not have "
                       "enough stock the API answers 409 problem+json whose `available` member tells how many "
                       "copies can be ordered. 404 if the customer or a book does not exist.",
        "body": {"customerId": "Id of an existing customer (see GET /customers?email=...).",
                 "items": "One entry per book.", "bookId": "Id of the book.",
                 "quantity": "Number of copies (>= 1)."},
        "example": {"customerId": 1, "items": [{"bookId": 1, "quantity": 2}]},
    },
    ("get", "/orders/{orderId}"): {
        "summary": "Get one order",
        "description": "Returns the order with items, total (EUR), status and links to the allowed next actions.",
        "params": {"orderId": "Numeric order id."},
    },
    ("patch", "/orders/{orderId}"): {
        "summary": "Change an order's status",
        "description": "Allowed transitions: pending -> paid | cancelled, paid -> shipped | cancelled. "
                       "Shipped and cancelled orders are final; other transitions return 409 problem+json "
                       "with the `allowed` transitions. Cancelling returns the stock.",
        "params": {"orderId": "Numeric order id."},
        "body": {"status": "Target status: paid, shipped or cancelled."},
    },
}

BAD_DOCS = {
    ("post", "/api/getBookList"): {
        "summary": "Search the book catalog",
        "description": "Returns {c, res, more}. `res` is a page of at most 5 books; if `more` is true request "
                       "the next page with pg+1. Book fields: BkId=id, ttl=title, auth=author, g=genre, "
                       "prc=price in euro CENTS (999 = 9.99 EUR), qty_avail=stock. "
                       "All endpoints return HTTP 200; check `c`: 0=ok, 1=not found, 2=insufficient stock, "
                       "3=status change not allowed, 4=already exists, 5=invalid input.",
        "body": {"q1": "Free text matched against title and author.", "a": "Author name filter (substring).",
                 "g": "Genre: science-fiction, classic, mystery or non-fiction.",
                 "pg": "1-based page number (default 1)."},
    },
    ("post", "/api/fetchBk"): {
        "summary": "Get one book",
        "description": "Returns one book (fields as in getBookList, price in cents). c=1 if it does not exist.",
        "body": {"bid": "Numeric book id."},
    },
    ("post", "/api/cust_lookup"): {
        "summary": "Find a customer by email",
        "description": "Returns a list of customers {cust_id, NM=name, em=email}. Empty list if none.",
        "body": {"em": "Exact email address."},
    },
    ("post", "/api/addCustomer"): {
        "summary": "Register a customer",
        "description": "Creates a customer and returns {cust_id, NM, em}. c=4 if the email exists, c=5 if invalid.",
        "body": {"nm": "Full name.", "em": "Unique email address."},
    },
    ("post", "/api/doOrder"): {
        "summary": "Place an order",
        "description": "Creates a pending order (st=0) and reserves stock. Returns {oid, cust, st, lines, "
                       "amt=total in cents}. c=2 if a book lacks stock (check qty_avail with fetchBk and order "
                       "fewer), c=1 if the customer or a book does not exist.",
        "body": {"cid": "Customer id (cust_id from cust_lookup).",
                 "bk": "Order lines as a string 'bookId:quantity' separated by commas, e.g. '1:2,4:1'."},
        "example": {"cid": 1, "bk": "1:2"},
    },
    ("post", "/api/OrderInfo"): {
        "summary": "Get one order",
        "description": "Returns {oid, cust, st, lines, amt}. st: 0=pending, 1=paid, 2=shipped, 3=cancelled. "
                       "amt is the total in euro cents.",
        "body": {"oid": "Numeric order id."},
    },
    ("post", "/api/updOrd"): {
        "summary": "Change an order's status",
        "description": "st: 1=paid, 2=shipped, 3=cancelled. Allowed: pending->paid|cancelled, "
                       "paid->shipped|cancelled; shipped and cancelled are final (c=3 otherwise). "
                       "Cancelling returns the stock.",
        "body": {"oid": "Numeric order id.", "st": "Target status code (1, 2 or 3)."},
    },
    ("post", "/api/listOrdersForCust"): {
        "summary": "List a customer's orders",
        "description": "Returns the customer's orders oldest first (last = most recent). Fields as in OrderInfo.",
        "body": {"cust": "Customer id."},
    },
}

DOCS = {"good": GOOD_DOCS, "bad": BAD_DOCS}
_TEXT_KEYS = ("summary", "description", "title", "example", "examples")


def _strip(node):
    if isinstance(node, dict):
        for k in _TEXT_KEYS:
            node.pop(k, None)
        for v in node.values():
            _strip(v)
    elif isinstance(node, list):
        for v in node:
            _strip(v)


def apply_docs(spec: dict, design: str, docs: str) -> dict:
    """Return a copy of `spec` with the documentation factor applied."""
    spec = copy.deepcopy(spec)
    info = spec.get("info", {})
    # Remove FastAPI's generic 422 responses: they are not part of either design's contract.
    for path_item in spec.get("paths", {}).values():
        for op in path_item.values():
            op.get("responses", {}).pop("422", None)
    for name in ("HTTPValidationError", "ValidationError"):
        spec.get("components", {}).get("schemas", {}).pop(name, None)
    _strip(spec)
    spec["info"] = {"title": info.get("title", "Bookstore API"), "version": info.get("version", "1.0")}
    if docs == "poor":
        return spec

    schemas = spec.get("components", {}).get("schemas", {})
    table = DOCS[design]

    def describe_schema(schema: dict, texts: dict):
        if "$ref" in schema:
            schema = schemas[schema["$ref"].split("/")[-1]]
        for prop, sub in schema.get("properties", {}).items():
            if prop in texts:
                sub["description"] = texts[prop]
            if sub.get("type") == "array" and "items" in sub:
                describe_schema(sub["items"], texts)

    for path, path_item in spec.get("paths", {}).items():
        for method, op in path_item.items():
            d = table.get((method, path))
            if not d:
                continue
            op["summary"] = d["summary"]
            op["description"] = d["description"]
            for p in op.get("parameters", []):
                if p["name"] in d.get("params", {}):
                    p["description"] = d["params"][p["name"]]
            content = op.get("requestBody", {}).get("content", {}).get("application/json")
            if content:
                describe_schema(content["schema"], d.get("body", {}))
                if "example" in d:
                    content["example"] = d["example"]
    return spec
