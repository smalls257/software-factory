"""
TokenBudgetAllocator — sectioned token budget with spillover.

Sections: memories | graph_facts | conversation
Unused tokens from one section spill into the next.
When include_graph=False, graph allocation merges into memories.
"""

from dataclasses import dataclass, field

from .scoring import ScoredItem


@dataclass
class BudgetAllocation:
    memories: float = 0.65
    graph_facts: float = 0.25
    conversation: float = 0.10


@dataclass
class BudgetResult:
    included: list[ScoredItem]
    excluded: list[ScoredItem]
    tokens_by_section: dict[str, int] = field(default_factory=dict)
    total_tokens_used: int = 0


class TokenBudgetAllocator:
    def __init__(self, allocation: BudgetAllocation | None = None):
        self._default = allocation or BudgetAllocation()

    def allocate(
        self,
        memories: list[ScoredItem],
        graph_facts: list[ScoredItem],
        total_budget: int,
        include_graph: bool,
        allocation: BudgetAllocation | None = None,
    ) -> BudgetResult:
        alloc = allocation or self._default

        if include_graph:
            mem_budget = int(total_budget * alloc.memories)
            graph_budget = int(total_budget * alloc.graph_facts)
            conv_budget = int(total_budget * alloc.conversation)
        else:
            # No graph — merge graph allocation into memories
            mem_budget = int(total_budget * (alloc.memories + alloc.graph_facts))
            graph_budget = 0
            conv_budget = int(total_budget * alloc.conversation)

        included: list[ScoredItem] = []
        excluded: list[ScoredItem] = []
        tokens_by_section: dict[str, int] = {"memories": 0, "graph_facts": 0, "conversation": conv_budget}

        # Fill memories section
        mem_used, mem_spill = _fill_section(memories, mem_budget)
        for item, used in mem_used:
            included.append(item)
            tokens_by_section["memories"] += used
        for item in mem_spill:
            excluded.append(item)

        mem_leftover = mem_budget - tokens_by_section["memories"]

        # Fill graph section (+ any leftover from memories)
        if include_graph:
            effective_graph_budget = graph_budget + mem_leftover
            graph_used, graph_spill = _fill_section(graph_facts, effective_graph_budget)
            for item, used in graph_used:
                included.append(item)
                tokens_by_section["graph_facts"] += used
            for item in graph_spill:
                excluded.append(item)

        total = tokens_by_section["memories"] + tokens_by_section["graph_facts"]
        return BudgetResult(
            included=included,
            excluded=excluded,
            tokens_by_section=tokens_by_section,
            total_tokens_used=total,
        )


def _fill_section(
    items: list[ScoredItem],
    budget: int,
) -> tuple[list[tuple[ScoredItem, int]], list[ScoredItem]]:
    """Greedily pack items into budget. Returns (included_with_tokens, excluded)."""
    used = 0
    included: list[tuple[ScoredItem, int]] = []
    excluded: list[ScoredItem] = []
    for item in items:
        tokens = item.token_estimate
        if used + tokens <= budget:
            included.append((item, tokens))
            used += tokens
        else:
            excluded.append(item)
    return included, excluded
