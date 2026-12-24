"""Shared domain model and in-memory store.

All four API variants are thin HTTP facades over this single store, so business
logic is identical across variants; only the interface (design + documentation)
changes. This is what makes the comparison controlled.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Optional

ORDER_STATUSES = ("pending", "paid", "shipped", "cancelled")
# Allowed status transitions (business rules shared by every variant).
TRANSITIONS = {
    "pending": {"paid", "cancelled"},
    "paid": {"shipped", "cancelled"},
    "shipped": set(),
    "cancelled": set(),
}


class DomainError(Exception):
    """Business-rule violation. `kind` is variant-neutral; each API maps it."""

    def __init__(self, kind: str, message: str, **extra):
        super().__init__(message)
        self.kind = kind  # not_found | out_of_stock | invalid_transition | conflict | validation
        self.message = message
        self.extra = extra


SEED_BOOKS = [
    # id, title, author, genre, price, stock, isbn
    (1, "Dune", "Frank Herbert", "science-fiction", 9.99, 12, "9780441013593"),
    (2, "The Left Hand of Darkness", "Ursula K. Le Guin", "science-fiction", 8.50, 5, "9780441478125"),
    (3, "The Dispossessed", "Ursula K. Le Guin", "science-fiction", 10.25, 3, "9780061054884"),
    (4, "Neuromancer", "William Gibson", "science-fiction", 7.99, 8, "9780441569595"),
    (5, "Foundation", "Isaac Asimov", "science-fiction", 8.99, 10, "9780553293357"),
    (6, "Hyperion", "Dan Simmons", "science-fiction", 9.49, 4, "9780553283686"),
    (7, "Snow Crash", "Neal Stephenson", "science-fiction", 9.75, 6, "9780553380958"),
    (8, "Pride and Prejudice", "Jane Austen", "classic", 5.99, 15, "9780141439518"),
    (9, "Crime and Punishment", "Fyodor Dostoevsky", "classic", 7.49, 7, "9780143058144"),
    (10, "The Name of the Rose", "Umberto Eco", "mystery", 11.20, 2, "9780156001311"),
    (11, "Gone Girl", "Gillian Flynn", "mystery", 8.80, 9, "9780307588371"),
    (12, "Sapiens", "Yuval Noah Harari", "non-fiction", 12.99, 11, "9780062316097"),
]
SEED_CUSTOMERS = [
    (1, "Ayşe Yılmaz", "ayse@example.com"),
    (2, "Can Öztürk", "can@example.com"),
    (3, "Deniz Arslan", "deniz@example.com"),
]
# id, customer_id, items[(book_id, qty)], status
SEED_ORDERS = [
    (1, 2, [(8, 1)], "paid"),
    (2, 1, [(12, 1), (9, 2)], "pending"),
    (3, 3, [(5, 1)], "pending"),
    (4, 2, [(11, 1)], "shipped"),
    (5, 2, [(4, 1)], "pending"),  # Can's most recent order
]


@dataclass
class Book:
    id: int
    title: str
    author: str
    genre: str
    price: float
    stock: int
    isbn: str


@dataclass
class Customer:
    id: int
    name: str
    email: str


@dataclass
class Order:
    id: int
    customer_id: int
    items: list  # list[tuple[int, int]]
    status: str = "pending"

    def total(self, store: "Store") -> float:
        return round(sum(store.books[b].price * q for b, q in self.items), 2)


@dataclass
class Store:
    books: dict = field(default_factory=dict)
    customers: dict = field(default_factory=dict)
    orders: dict = field(default_factory=dict)

    # ------------------------------------------------------------------ setup
    @classmethod
    def seeded(cls) -> "Store":
        s = cls()
        for b in SEED_BOOKS:
            s.books[b[0]] = Book(*b)
        for c in SEED_CUSTOMERS:
            s.customers[c[0]] = Customer(*c)
        for oid, cid, items, status in SEED_ORDERS:
            s.orders[oid] = Order(oid, cid, list(items), status)
        return s

    def snapshot(self) -> "Store":
        return copy.deepcopy(self)

    # ------------------------------------------------------------------ books
    def search_books(self, text: Optional[str] = None, author: Optional[str] = None,
                     genre: Optional[str] = None) -> list:
        out = list(self.books.values())
        if text:
            t = text.lower()
            out = [b for b in out if t in b.title.lower() or t in b.author.lower()]
        if author:
            a = author.lower()
            out = [b for b in out if a in b.author.lower()]
        if genre:
            out = [b for b in out if b.genre == genre.lower()]
        return sorted(out, key=lambda b: b.id)

    def get_book(self, book_id: int) -> Book:
        if book_id not in self.books:
            raise DomainError("not_found", f"Book {book_id} does not exist.", resource="book", id=book_id)
        return self.books[book_id]

    # -------------------------------------------------------------- customers
    def find_customers(self, email: Optional[str] = None, name: Optional[str] = None) -> list:
        out = list(self.customers.values())
        if email:
            out = [c for c in out if c.email.lower() == email.lower()]
        if name:
            out = [c for c in out if name.lower() in c.name.lower()]
        return out

    def get_customer(self, customer_id: int) -> Customer:
        if customer_id not in self.customers:
            raise DomainError("not_found", f"Customer {customer_id} does not exist.",
                              resource="customer", id=customer_id)
        return self.customers[customer_id]

    def create_customer(self, name: str, email: str) -> Customer:
        if not name or not email or "@" not in email:
            raise DomainError("validation", "A non-empty name and a valid email are required.")
        if self.find_customers(email=email):
            raise DomainError("conflict", f"A customer with email {email} already exists.")
        cid = max(self.customers, default=0) + 1
        self.customers[cid] = Customer(cid, name, email)
        return self.customers[cid]

    # ----------------------------------------------------------------- orders
    def create_order(self, customer_id: int, items: list) -> Order:
        self.get_customer(customer_id)
        if not items:
            raise DomainError("validation", "An order needs at least one item.")
        merged: dict = {}
        for book_id, qty in items:
            if qty < 1:
                raise DomainError("validation", "Quantity must be at least 1.")
            merged[book_id] = merged.get(book_id, 0) + qty
        for book_id, qty in merged.items():
            book = self.get_book(book_id)
            if book.stock < qty:
                raise DomainError("out_of_stock",
                                  f"Only {book.stock} copies of '{book.title}' are in stock; "
                                  f"{qty} were requested.",
                                  book_id=book_id, available=book.stock, requested=qty)
        for book_id, qty in merged.items():
            self.books[book_id].stock -= qty
        oid = max(self.orders, default=0) + 1
        self.orders[oid] = Order(oid, customer_id, list(merged.items()), "pending")
        return self.orders[oid]

    def get_order(self, order_id: int) -> Order:
        if order_id not in self.orders:
            raise DomainError("not_found", f"Order {order_id} does not exist.", resource="order", id=order_id)
        return self.orders[order_id]

    def orders_of(self, customer_id: int) -> list:
        self.get_customer(customer_id)
        return sorted((o for o in self.orders.values() if o.customer_id == customer_id), key=lambda o: o.id)

    def set_order_status(self, order_id: int, status: str) -> Order:
        order = self.get_order(order_id)
        if status not in ORDER_STATUSES:
            raise DomainError("validation", f"Unknown status '{status}'. Allowed: {', '.join(ORDER_STATUSES)}.")
        if status == order.status:
            return order
        if status not in TRANSITIONS[order.status]:
            raise DomainError("invalid_transition",
                              f"Order {order_id} is '{order.status}' and cannot become '{status}'.",
                              current=order.status, allowed=sorted(TRANSITIONS[order.status]))
        if status == "cancelled":
            for book_id, qty in order.items:
                self.books[book_id].stock += qty
        order.status = status
        return order
