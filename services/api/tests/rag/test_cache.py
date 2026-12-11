"""LRU cache tests: normalization, key composition, eviction, get_or_put."""
import pytest

from app.rag.cache import RagLRUCache


def test_key_normalization_case_whitespace_cat_order():
    c = RagLRUCache(maxsize=8)
    k1 = c.make_key("Сколько  стоит   тариф?", ["pricing", "FAQ"], "1.0.0", "v1")
    k2 = c.make_key("сколько стоит тариф?", ["faq", "PRICING"], "1.0.0", "v1")
    assert k1 == k2, "case/whitespace/category-order must not change the key"


def test_key_composition_changes():
    c = RagLRUCache(maxsize=8)
    base = c.make_key("query", ["pricing"], "1.0.0", "v1")
    assert base != c.make_key("other", ["pricing"], "1.0.0", "v1")
    assert base != c.make_key("query", ["objections"], "1.0.0", "v1")
    assert base != c.make_key("query", ["pricing"], "2.0.0", "v1"), "script_version must be in key"
    assert base != c.make_key("query", ["pricing"], "1.0.0", "v2"), "kb_revision must be in key"


def test_hit_miss_counters_and_lru_order():
    c = RagLRUCache(maxsize=2)
    c.put("a", 1)
    c.put("b", 2)
    assert c.get("a") == 1
    c.put("c", 3)  # evicts LRU = b (a was refreshed by the get above)
    assert c.get("b") is None
    assert c.get("a") == 1 and c.get("c") == 3
    assert c.hits == 3 and c.misses == 1
    assert c.size == 2


def test_get_or_put_factory_called_once_on_repeats():
    c = RagLRUCache(maxsize=8)
    calls = []

    def factory():
        calls.append(1)
        return ["chunk"]

    k = c.make_key("q", ["cat"], "sv", "kb")
    assert c.get_or_put(k, factory) == ["chunk"]
    assert c.get_or_put(k, factory) == ["chunk"]
    assert c.get_or_put(k, factory) == ["chunk"]
    assert len(calls) == 1, "repeated identical query must be served from cache"
