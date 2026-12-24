"""Application factory for the four experimental variants.

    variant  design  docs
    GD       good    rich     (D+ Doc+)
    GP       good    poor     (D+ Doc-)
    BD       bad     rich     (D- Doc+)
    BP       bad     poor     (D- Doc-)

Run one variant as a real server:
    uvicorn "bench.app:create_app_from_env" --factory   (BENCH_VARIANT=GD)
"""
from __future__ import annotations

import os
import re

from fastapi import FastAPI
from fastapi.routing import APIRoute

from .apis import bad, good
from .docs import apply_docs
from .domain import Store

VARIANTS = {"GD": ("good", "rich"), "GP": ("good", "poor"), "BD": ("bad", "rich"), "BP": ("bad", "poor")}


def _operation_id(route: APIRoute) -> str:
    """Tool names are derived mechanically from method + path, so the *design*
    (not hand-written names) is what the agent sees, e.g. get_books_bookId,
    post_api_getBookList."""
    method = sorted(route.methods)[0].lower()
    path = re.sub(r"[{}]", "", route.path_format).strip("/").replace("/", "_")
    return f"{method}_{path}" if path else method


class BenchApp(FastAPI):
    """FastAPI app that owns a resettable Store and serves the variant's OpenAPI."""

    def __init__(self, variant: str):
        if variant not in VARIANTS:
            raise ValueError(f"Unknown variant {variant!r}; choose one of {sorted(VARIANTS)}")
        design, docs = VARIANTS[variant]
        super().__init__(title="Bookstore API", version="1.0", generate_unique_id_function=_operation_id)
        self.variant, self.design, self.docs = variant, design, docs
        self.store = Store.seeded()
        (good if design == "good" else bad).build(self, lambda: self.store)

    def reset(self) -> None:
        self.store = Store.seeded()

    def openapi(self):  # type: ignore[override]
        if not self.openapi_schema:
            self.openapi_schema = apply_docs(super().openapi(), self.design, self.docs)
        return self.openapi_schema


def create_app(variant: str = "GD") -> BenchApp:
    return BenchApp(variant)


def create_app_from_env() -> BenchApp:
    return BenchApp(os.environ.get("BENCH_VARIANT", "GD"))
