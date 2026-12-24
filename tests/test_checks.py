"""Answer checks must judge the stated count, not incidental numbers."""
import pytest

from bench.tasks import TASKS_BY_ID


@pytest.mark.parametrize("answer, ok", [
    ("There are **2** books:\n\n1. *The Left Hand of Darkness* (ID: 2)\n2. *The Dispossessed* (ID: 3)", True),
    ("There are 2 books:\n1. A (ID: 2) – €8.50 (5 copies)\n2. B (ID: 3) – €10.25 (3 copies in stock)", True),
    ("Two books by Ursula K. Le Guin are in the catalog.", True),
    ("1. The Left Hand of Darkness\n2. The Dispossessed\n\nThat makes 2 books.", True),
    ("There are 3 books:\n1. A\n2. B\n3. C", False),
    ("There are 12 books, 2 of them in stock.", False),
    ("I found one book (ID: 2).", False),
    ("I could not find any.", False),
])
def test_book_count(answer, ok):
    assert TASKS_BY_ID["T02"].check(None, None, answer) is ok
