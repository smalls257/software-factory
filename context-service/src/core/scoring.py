"""
ScoringEngine — multi-signal ranking for context compilation.

Signals (all normalized to [0, 1]):
  similarity  — cosine score from Qdrant (primary)
  recency     — exponential decay from created_at / valid_at
  confidence  — extraction confidence
  frequency   — log-scaled access count
  scope_match — how well candidate scope matches the request

Weights are fixed for all roles. Tuning these requires understanding of the
scoring math; the defaults are well-calibrated for general use.
"""

import math
from dataclasses import dataclass, field
from datetime import datetime, timezone


@dataclass
class ScoringWeights:
    similarity: float = 0.45
    recency: float = 0.15
    confidence: float = 0.15
    frequency: float = 0.10
    scope_match: float = 0.15
    recency_decay_rate: float = 0.01  # half-life ~69 days


DEFAULT_WEIGHTS = ScoringWeights()

# Scope hierarchy score — more specific = higher score
_SCOPE_HIERARCHY = {
    "directory": 1.0,
    "repo": 0.85,
    "project": 0.70,
    "org": 0.40,
}


@dataclass
class ScoredItem:
    id: str
    content: str
    memory_type: str
    scope: str
    confidence: float
    similarity: float
    composite_score: float
    signals: dict[str, float] = field(default_factory=dict)
    source: str = "memory"   # "memory" | "graph_fact"
    token_estimate: int = 0


def _recency_score(ts: datetime | None, decay_rate: float) -> float:
    if ts is None:
        return 0.5  # neutral when unknown
    now = datetime.now(timezone.utc)
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    age_days = max(0.0, (now - ts).total_seconds() / 86400)
    return math.exp(-decay_rate * age_days)


def _frequency_score(access_count: int, max_count: int) -> float:
    if max_count <= 0:
        return 0.0
    return min(1.0, math.log1p(access_count) / math.log1p(max_count))


def _scope_match_score(candidate_scope: str, candidate_scope_id: str | None,
                       request_project_id: str | None) -> float:
    # Exact project match trumps everything
    if request_project_id and candidate_scope_id == request_project_id:
        return 1.0
    return _SCOPE_HIERARCHY.get(candidate_scope, 0.4)


class ScoringEngine:
    def __init__(self, weights: ScoringWeights | None = None):
        self._default_weights = weights or DEFAULT_WEIGHTS

    @property
    def weights(self) -> ScoringWeights:
        return self._default_weights

    def score_memories(
        self,
        candidates: list,          # list[VectorResult]
        memory_metadata: dict,     # {id: Memory}
        request_project_id: str | None,
        weights: ScoringWeights | None = None,
    ) -> list[ScoredItem]:
        w = weights or self._default_weights
        access_counts = [
            memory_metadata[c.id].access_count
            if c.id in memory_metadata else 0
            for c in candidates
        ]
        max_count = max(access_counts, default=1)

        scored = []
        for candidate, ac in zip(candidates, access_counts):
            meta = memory_metadata.get(candidate.id)
            created_at = meta.created_at if meta else None
            confidence = meta.confidence if meta else candidate.metadata.get("confidence", 0.8)
            scope = candidate.metadata.get("scope", "project")
            scope_id = candidate.metadata.get("scope_id")

            sim = candidate.score
            rec = _recency_score(created_at, w.recency_decay_rate)
            conf = confidence
            freq = _frequency_score(ac, max_count)
            sc = _scope_match_score(scope, scope_id, request_project_id)

            composite = (
                w.similarity * sim
                + w.recency * rec
                + w.confidence * conf
                + w.frequency * freq
                + w.scope_match * sc
            )

            scored.append(ScoredItem(
                id=candidate.id,
                content=candidate.content,
                memory_type=candidate.metadata.get("memory_type", "fact"),
                scope=scope,
                confidence=confidence,
                similarity=sim,
                composite_score=composite,
                signals={"similarity": sim, "recency": rec, "confidence": conf,
                         "frequency": freq, "scope_match": sc},
                source="memory",
                token_estimate=len(candidate.content) // 4,
            ))

        scored.sort(key=lambda x: x.composite_score, reverse=True)
        return scored

    def score_graph_facts(
        self,
        facts: list[dict],
        access_counts: dict[str, int],   # {fact_uuid: count}
        request_project_id: str | None,
        weights: ScoringWeights | None = None,
    ) -> list[ScoredItem]:
        w = weights or self._default_weights
        max_count = max(access_counts.values(), default=1) if access_counts else 1

        scored = []
        for fact in facts:
            uuid = fact.get("uuid", "")
            ac = access_counts.get(uuid, 0)

            # valid_at from Graphiti serves as the recency signal
            valid_at_raw = fact.get("valid_at")
            valid_at = None
            if valid_at_raw:
                try:
                    valid_at = datetime.fromisoformat(valid_at_raw)
                except ValueError:
                    pass

            sim = 0.75     # graph facts are pre-filtered by semantic search; treat as relevant
            rec = _recency_score(valid_at, w.recency_decay_rate)
            conf = 0.80    # default graph confidence
            freq = _frequency_score(ac, max_count)
            sc = _scope_match_score("project", None, request_project_id)

            composite = (
                w.similarity * sim
                + w.recency * rec
                + w.confidence * conf
                + w.frequency * freq
                + w.scope_match * sc
            )

            content = fact.get("fact", "")
            scored.append(ScoredItem(
                id=uuid,
                content=content,
                memory_type="fact",
                scope="project",
                confidence=conf,
                similarity=sim,
                composite_score=composite,
                signals={"similarity": sim, "recency": rec, "confidence": conf,
                         "frequency": freq, "scope_match": sc},
                source="graph_fact",
                token_estimate=len(content) // 4,
            ))

        scored.sort(key=lambda x: x.composite_score, reverse=True)
        return scored
