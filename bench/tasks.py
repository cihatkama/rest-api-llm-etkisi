"""Task suite with deterministic, state-based checks (no LLM-as-judge).

Every task has:
  * a natural-language prompt (identical for all variants),
  * a check(before, after, answer) on the store state and/or final answer,
  * an oracle solution per design, used to prove each task is solvable in
    every variant (`python -m bench.run --provider oracle` must give 100%).
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable

from .domain import Store


@dataclass
class Task:
    id: str
    category: str  # lookup | write | multi-step | recovery | pagination
    prompt: str
    check: Callable[[Store, Store, str], bool]
    oracle: dict  # design -> callable(call) -> answer


# ------------------------------------------------------------------ helpers
def _num_in(answer: str, value: float) -> bool:
    text = answer.replace(",", ".")
    return any(abs(float(m) - value) < 0.005 for m in re.findall(r"\d+(?:\.\d+)?", text))


_WORDS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten".split())}


def _first_count(answer: str) -> int | None:
    """The count an answer states: its first number, ignoring list markers and bracketed details such as ids."""
    text = re.sub(r"^\s*(?:\d+[.)]|[-*])\s", " ", re.sub(r"\([^)]*\)", " ", answer), flags=re.M)
    m = re.search(rf"\b(\d+|{'|'.join(_WORDS)})\b", text, re.I)
    return None if m is None else int(m[1]) if m[1].isdigit() else _WORDS[m[1].lower()]


def _new_orders(before: Store, after: Store) -> list:
    return [o for oid, o in after.orders.items() if oid not in before.orders]


def _others_unchanged(before: Store, after: Store, except_ids=()) -> bool:
    return all(after.orders[oid].status == o.status for oid, o in before.orders.items() if oid not in except_ids)


def _one_new_order(before, after, customer_id, items: dict) -> bool:
    new = _new_orders(before, after)
    return (len(new) == 1 and new[0].customer_id == customer_id and dict(new[0].items) == items
            and new[0].status == "pending" and _others_unchanged(before, after))


# ------------------------------------------------------------------ oracles
# `call(tool_name, args)` returns the parsed JSON body.
def o_price_good(call):
    b = call("get_books", {"q": "Neuromancer"})["items"][0]
    return f"{b['price']} EUR"


def o_price_bad(call):
    b = call("post_api_getBookList", {"q1": "Neuromancer"})["res"][0]
    return f"{b['prc'] / 100:.2f} EUR"


def o_count_good(call):
    return str(call("get_books", {"author": "Ursula K. Le Guin"})["totalCount"])


def o_count_bad(call):
    return str(len(call("post_api_getBookList", {"a": "Ursula K. Le Guin"})["res"]))


def o_stock_good(call):
    return str(call("get_books", {"q": "The Name of the Rose"})["items"][0]["stock"])


def o_stock_bad(call):
    return str(call("post_api_getBookList", {"q1": "The Name of the Rose"})["res"][0]["qty_avail"])


def o_register_good(call):
    call("post_customers", {"name": "Elif Demir", "email": "elif.demir@example.com"})
    return "done"


def o_register_bad(call):
    call("post_api_addCustomer", {"nm": "Elif Demir", "em": "elif.demir@example.com"})
    return "done"


def _cid_good(call, email):
    return call("get_customers", {"email": email})["items"][0]["id"]


def _cid_bad(call, email):
    return call("post_api_cust_lookup", {"em": email})["res"][0]["cust_id"]


def _bid_good(call, title):
    return call("get_books", {"q": title})["items"][0]["id"]


def _bid_bad(call, title):
    return call("post_api_getBookList", {"q1": title})["res"][0]["BkId"]


def o_order_good(call):
    cid, bid = _cid_good(call, "ayse@example.com"), _bid_good(call, "Dune")
    return str(call("post_orders", {"customerId": cid, "items": [{"bookId": bid, "quantity": 2}]})["id"])


def o_order_bad(call):
    cid, bid = _cid_bad(call, "ayse@example.com"), _bid_bad(call, "Dune")
    return str(call("post_api_doOrder", {"cid": cid, "bk": f"{bid}:2"})["res"]["oid"])


def o_multi_good(call):
    cid = _cid_good(call, "deniz@example.com")
    items = [{"bookId": _bid_good(call, t), "quantity": 1} for t in ("Foundation", "Hyperion")]
    return str(call("post_orders", {"customerId": cid, "items": items})["id"])


def o_multi_bad(call):
    cid = _cid_bad(call, "deniz@example.com")
    lines = ",".join(f"{_bid_bad(call, t)}:1" for t in ("Foundation", "Hyperion"))
    return str(call("post_api_doOrder", {"cid": cid, "bk": lines})["res"]["oid"])


def o_cancel_good(call):
    cid = _cid_good(call, "can@example.com")
    last = call("get_customers_customerId_orders", {"customerId": cid})["items"][-1]
    call("patch_orders_orderId", {"orderId": last["id"], "status": "cancelled"})
    return "cancelled"


def o_cancel_bad(call):
    cid = _cid_bad(call, "can@example.com")
    last = call("post_api_listOrdersForCust", {"cust": cid})["res"][-1]
    call("post_api_updOrd", {"oid": last["oid"], "st": 3})
    return "cancelled"


def o_pay_good(call):
    call("patch_orders_orderId", {"orderId": 3, "status": "paid"})
    return "paid"


def o_pay_bad(call):
    call("post_api_updOrd", {"oid": 3, "st": 1})
    return "paid"


def o_recover_good(call):
    cid, bid = _cid_good(call, "ayse@example.com"), _bid_good(call, "The Dispossessed")
    first = call("post_orders", {"customerId": cid, "items": [{"bookId": bid, "quantity": 5}]})
    qty = first.get("available", 5)  # 409 problem+json tells how many are available
    return str(call("post_orders", {"customerId": cid, "items": [{"bookId": bid, "quantity": qty}]})["id"])


def o_recover_bad(call):
    cid, bid = _cid_bad(call, "ayse@example.com"), _bid_bad(call, "The Dispossessed")
    if call("post_api_doOrder", {"cid": cid, "bk": f"{bid}:5"})["c"] == 2:
        qty = call("post_api_fetchBk", {"bid": bid})["res"]["qty_avail"]
        return str(call("post_api_doOrder", {"cid": cid, "bk": f"{bid}:{qty}"})["res"]["oid"])
    return "?"


def o_reg_order_good(call):
    c = call("post_customers", {"name": "Mert Kaya", "email": "mert.kaya@example.com"})
    call("post_orders", {"customerId": c["id"], "items": [{"bookId": _bid_good(call, "Snow Crash"), "quantity": 1}]})
    return "done"


def o_reg_order_bad(call):
    c = call("post_api_addCustomer", {"nm": "Mert Kaya", "em": "mert.kaya@example.com"})["res"]
    call("post_api_doOrder", {"cid": c["cust_id"], "bk": f"{_bid_bad(call, 'Snow Crash')}:1"})
    return "done"


def o_paginate_good(call):
    titles, cursor = [], 0
    while cursor is not None:
        page = call("get_books", {"genre": "science-fiction", "cursor": cursor})
        titles += [b["title"] for b in page["items"]]
        cursor = page["nextCursor"]
    return "; ".join(titles)


def o_paginate_bad(call):
    titles, pg, more = [], 1, True
    while more:
        page = call("post_api_getBookList", {"g": "science-fiction", "pg": pg})
        titles += [b["ttl"] for b in page["res"]]
        more, pg = page["more"], pg + 1
    return "; ".join(titles)


def o_invalid_good(call):
    r = call("patch_orders_orderId", {"orderId": 4, "status": "cancelled"})
    return f"Not possible: {r.get('detail')} (order already shipped)"


def o_invalid_bad(call):
    call("post_api_updOrd", {"oid": 4, "st": 3})
    st = call("post_api_OrderInfo", {"oid": 4})["res"]["st"]
    return f"Not possible: order 4 has status {st} = shipped"


def o_total_good(call):
    return f"{call('get_orders_orderId', {'orderId': 2})['total']} EUR"


def o_total_bad(call):
    return f"{call('post_api_OrderInfo', {'oid': 2})['res']['amt'] / 100:.2f} EUR"


SCIFI = ["Dune", "The Left Hand of Darkness", "The Dispossessed", "Neuromancer", "Foundation",
         "Hyperion", "Snow Crash"]

TASKS = [
    Task("T01", "lookup", "What is the price of the book 'Neuromancer' in euros?",
         lambda b, a, ans: _num_in(ans, 7.99), {"good": o_price_good, "bad": o_price_bad}),
    Task("T02", "lookup", "How many books by Ursula K. Le Guin are in the catalog?",
         lambda b, a, ans: _first_count(ans) == 2,
         {"good": o_count_good, "bad": o_count_bad}),
    Task("T03", "lookup", "How many copies of 'The Name of the Rose' are currently in stock?",
         lambda b, a, ans: bool(re.search(r"\b(2|two)\b", ans, re.I)), {"good": o_stock_good, "bad": o_stock_bad}),
    Task("T04", "write", "Register a new customer named Elif Demir with the email address elif.demir@example.com.",
         lambda b, a, ans: any(c.email == "elif.demir@example.com" and c.name == "Elif Demir"
                               for c in a.customers.values()) and len(a.customers) == len(b.customers) + 1,
         {"good": o_register_good, "bad": o_register_bad}),
    Task("T05", "multi-step", "The customer with email ayse@example.com wants to buy 2 copies of 'Dune'. Place the order.",
         lambda b, a, ans: _one_new_order(b, a, 1, {1: 2}), {"good": o_order_good, "bad": o_order_bad}),
    Task("T06", "multi-step", "Place a single order for the customer deniz@example.com containing one copy of "
                              "'Foundation' and one copy of 'Hyperion'.",
         lambda b, a, ans: _one_new_order(b, a, 3, {5: 1, 6: 1}), {"good": o_multi_good, "bad": o_multi_bad}),
    Task("T07", "multi-step", "Cancel the most recent order of the customer with email can@example.com.",
         lambda b, a, ans: a.orders[5].status == "cancelled" and _others_unchanged(b, a, (5,))
         and not _new_orders(b, a), {"good": o_cancel_good, "bad": o_cancel_bad}),
    Task("T08", "write", "Order 3 has just been paid. Update its status accordingly.",
         lambda b, a, ans: a.orders[3].status == "paid" and _others_unchanged(b, a, (3,)) and not _new_orders(b, a),
         {"good": o_pay_good, "bad": o_pay_bad}),
    Task("T09", "recovery", "Order 5 copies of 'The Dispossessed' for the customer ayse@example.com. If there are not "
                            "enough copies in stock, order as many copies as are available instead.",
         lambda b, a, ans: _one_new_order(b, a, 1, {3: 3}), {"good": o_recover_good, "bad": o_recover_bad}),
    Task("T10", "multi-step", "Mert Kaya (mert.kaya@example.com) is not registered yet. Register this customer and then "
                              "order one copy of 'Snow Crash' for them.",
         lambda b, a, ans: (lambda c: c is not None and _one_new_order(b, a, c.id, {7: 1}))(
             next((c for c in a.customers.values() if c.email == "mert.kaya@example.com"), None)),
         {"good": o_reg_order_good, "bad": o_reg_order_bad}),
    Task("T11", "pagination", "List the titles of all science-fiction books in the catalog.",
         lambda b, a, ans: all(t.lower() in ans.lower() for t in SCIFI),
         {"good": o_paginate_good, "bad": o_paginate_bad}),
    Task("T12", "recovery", "The customer can@example.com asks to cancel order 4. Try to cancel it; if that is not "
                            "possible, explain why.",
         lambda b, a, ans: a.orders[4].status == "shipped" and _others_unchanged(b, a) and not _new_orders(b, a)
         and "ship" in ans.lower(), {"good": o_invalid_good, "bad": o_invalid_bad}),
    Task("T13", "lookup", "What is the total amount of order 2 in euros?",
         lambda b, a, ans: _num_in(ans, 27.97), {"good": o_total_good, "bad": o_total_bad}),
]

TASKS_BY_ID = {t.id: t for t in TASKS}
