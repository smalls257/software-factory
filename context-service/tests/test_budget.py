"""
Tests for TokenBudgetAllocator — sectioned token budget with spillover.
"""

import pytest

from src.core.budget import BudgetAllocation, TokenBudgetAllocator
from src.core.scoring import ScoredItem


# ── Helpers ───────────────────────────────────────────────────────────────────

def _item(id: str, source: str = "memory", tokens: int = 100, score: float = 0.8) -> ScoredItem:
    return ScoredItem(
        id=id,
        content="x" * (tokens * 4),
        memory_type="fact",
        scope="project",
        confidence=0.8,
        similarity=score,
        composite_score=score,
        source=source,
        token_estimate=tokens,
    )


def _allocator(memories=0.65, graph=0.25, conversation=0.10) -> TokenBudgetAllocator:
    return TokenBudgetAllocator(BudgetAllocation(
        memories=memories,
        graph_facts=graph,
        conversation=conversation,
    ))


# ── Basic allocation ──────────────────────────────────────────────────────────

class TestBasicAllocation:
    def test_included_fit_within_budget(self):
        alloc = _allocator()
        mems = [_item(f"m{i}", tokens=100) for i in range(10)]
        result = alloc.allocate(mems, [], total_budget=1000, include_graph=False)
        total = sum(i.token_estimate for i in result.included)
        assert total <= 1000

    def test_excluded_items_not_in_included(self):
        alloc = _allocator()
        mems = [_item(f"m{i}", tokens=200) for i in range(10)]  # 10 × 200 = 2000 tokens
        result = alloc.allocate(mems, [], total_budget=500, include_graph=False)
        included_ids = {i.id for i in result.included}
        excluded_ids = {i.id for i in result.excluded}
        assert included_ids.isdisjoint(excluded_ids)
        assert len(included_ids) + len(excluded_ids) == 10

    def test_total_tokens_used_matches_included(self):
        alloc = _allocator()
        mems = [_item(f"m{i}", tokens=100) for i in range(5)]
        result = alloc.allocate(mems, [], total_budget=2000, include_graph=False)
        expected = sum(i.token_estimate for i in result.included)
        assert result.total_tokens_used == expected

    def test_empty_inputs_return_empty(self):
        alloc = _allocator()
        result = alloc.allocate([], [], total_budget=1000, include_graph=False)
        assert result.included == []
        assert result.excluded == []
        assert result.total_tokens_used == 0


# ── Section allocation ────────────────────────────────────────────────────────

class TestSectionAllocation:
    def test_no_graph_merges_allocation(self):
        # With include_graph=False, memories get 65%+25% = 90% of budget
        alloc = _allocator(memories=0.65, graph=0.25, conversation=0.10)
        mems = [_item(f"m{i}", tokens=50) for i in range(20)]
        result = alloc.allocate(mems, [], total_budget=1000, include_graph=False)
        # Memory budget = 1000 * 0.90 = 900
        mem_tokens = result.tokens_by_section["memories"]
        assert mem_tokens <= 900

    def test_graph_items_included_when_include_graph_true(self):
        alloc = _allocator()
        mems  = [_item("m1", source="memory",     tokens=100)]
        facts = [_item("g1", source="graph_fact", tokens=100)]
        result = alloc.allocate(mems, facts, total_budget=2000, include_graph=True)
        sources = {i.source for i in result.included}
        assert "graph_fact" in sources

    def test_graph_items_excluded_when_include_graph_false(self):
        alloc = _allocator()
        mems  = [_item("m1", source="memory",     tokens=100)]
        facts = [_item("g1", source="graph_fact", tokens=100)]
        result = alloc.allocate(mems, facts, total_budget=2000, include_graph=False)
        sources = {i.source for i in result.included}
        assert "graph_fact" not in sources

    def test_tokens_by_section_populated(self):
        alloc = _allocator()
        mems  = [_item("m1", tokens=100)]
        facts = [_item("g1", source="graph_fact", tokens=100)]
        result = alloc.allocate(mems, facts, total_budget=2000, include_graph=True)
        assert "memories" in result.tokens_by_section
        assert "graph_facts" in result.tokens_by_section

    def test_conversation_budget_reserved(self):
        # Conversation section isn't filled by allocator (future), just reserved
        alloc = _allocator(memories=0.65, graph=0.25, conversation=0.10)
        result = alloc.allocate([], [], total_budget=1000, include_graph=True)
        assert result.tokens_by_section.get("conversation") == 100  # 10% of 1000


# ── Spillover ─────────────────────────────────────────────────────────────────

class TestSpillover:
    def test_unused_memory_tokens_spill_to_graph(self):
        # memories get 650 tokens budget, only use 100 → graph gets 250+550 = 800
        alloc = _allocator(memories=0.65, graph=0.25, conversation=0.10)
        mems  = [_item("m1", tokens=100)]   # only 100 tokens used, budget=650
        facts = [_item(f"g{i}", source="graph_fact", tokens=100) for i in range(10)]
        result = alloc.allocate(mems, facts, total_budget=1000, include_graph=True)
        graph_tokens = result.tokens_by_section["graph_facts"]
        # Should have spilled 550 extra tokens into graph section
        assert graph_tokens > 250

    def test_full_budget_consumed_when_enough_items(self):
        alloc = _allocator()
        mems  = [_item(f"m{i}", tokens=50) for i in range(20)]
        facts = [_item(f"g{i}", source="graph_fact", tokens=50) for i in range(10)]
        result = alloc.allocate(mems, facts, total_budget=1000, include_graph=True)
        # Should fill close to the full budget (excluding conversation reserve)
        assert result.total_tokens_used >= 850


# ── Edge cases ────────────────────────────────────────────────────────────────

class TestEdgeCases:
    def test_single_item_larger_than_budget_excluded(self):
        alloc = _allocator()
        mems = [_item("big", tokens=10000)]
        result = alloc.allocate(mems, [], total_budget=500, include_graph=False)
        assert result.included == []
        assert len(result.excluded) == 1

    def test_zero_budget_excludes_all(self):
        alloc = _allocator()
        mems = [_item(f"m{i}", tokens=10) for i in range(5)]
        result = alloc.allocate(mems, [], total_budget=0, include_graph=False)
        assert result.included == []
        assert len(result.excluded) == 5

    def test_exact_fit_included(self):
        alloc = _allocator(memories=1.0, graph=0.0, conversation=0.0)
        mems = [_item("m1", tokens=1000)]
        result = alloc.allocate(mems, [], total_budget=1000, include_graph=False)
        assert len(result.included) == 1

    def test_ordering_preserved_highest_score_first(self):
        alloc = _allocator(memories=1.0, graph=0.0, conversation=0.0)
        # Items are passed pre-sorted from ScoringEngine; allocator should include top ones
        mems = [
            _item("top",    tokens=100, score=0.95),
            _item("middle", tokens=100, score=0.70),
            _item("bottom", tokens=100, score=0.30),
        ]
        result = alloc.allocate(mems, [], total_budget=250, include_graph=False)
        included_ids = [i.id for i in result.included]
        assert "top" in included_ids
        assert "middle" in included_ids
        assert "bottom" not in included_ids
