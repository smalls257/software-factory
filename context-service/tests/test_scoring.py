"""
Tests for ScoringEngine — multi-signal context ranking.

All tests are pure (no DB, no network). We construct VectorResult-like objects
and Memory-like objects directly.
"""

import math
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import pytest

from src.core.scoring import (
    DEFAULT_WEIGHTS,
    ScoringEngine,
    ScoringWeights,
    _frequency_score,
    _recency_score,
    _scope_match_score,
)


# ── Helpers ───────────────────────────────────────────────────────────────────

@dataclass
class FakeVectorResult:
    id: str
    content: str
    score: float
    metadata: dict


@dataclass
class FakeMemory:
    confidence: float
    created_at: datetime
    access_count: int
    scope: str = "project"
    scope_id: str = "proj-1"


def _now():
    return datetime.now(timezone.utc)


def _days_ago(n: float) -> datetime:
    return _now() - timedelta(days=n)


# ── _recency_score ─────────────────────────────────────────────────────────────

class TestRecencyScore:
    def test_brand_new_memory_scores_near_one(self):
        score = _recency_score(_now(), decay_rate=0.01)
        assert score > 0.99

    def test_one_day_old(self):
        score = _recency_score(_days_ago(1), decay_rate=0.01)
        expected = math.exp(-0.01 * 1)
        assert abs(score - expected) < 0.001

    def test_half_life_at_69_days(self):
        # With decay_rate=0.01, half-life ≈ ln(2)/0.01 ≈ 69.3 days
        score = _recency_score(_days_ago(69.3), decay_rate=0.01)
        assert abs(score - 0.5) < 0.01

    def test_old_memory_scores_low(self):
        score = _recency_score(_days_ago(365), decay_rate=0.01)
        assert score < 0.03

    def test_none_timestamp_returns_neutral(self):
        score = _recency_score(None, decay_rate=0.01)
        assert score == 0.5

    def test_naive_datetime_handled(self):
        naive = datetime.utcnow()
        # Should not raise
        score = _recency_score(naive, decay_rate=0.01)
        assert 0.0 <= score <= 1.0

    def test_faster_decay_rate(self):
        slow = _recency_score(_days_ago(30), decay_rate=0.01)
        fast = _recency_score(_days_ago(30), decay_rate=0.1)
        assert fast < slow


# ── _frequency_score ──────────────────────────────────────────────────────────

class TestFrequencyScore:
    def test_zero_count_is_zero(self):
        assert _frequency_score(0, max_count=100) == 0.0

    def test_max_count_is_one(self):
        assert _frequency_score(100, max_count=100) == 1.0

    def test_exceeds_max_capped(self):
        assert _frequency_score(200, max_count=100) == 1.0

    def test_log_scaling(self):
        score_10 = _frequency_score(10, max_count=100)
        score_50 = _frequency_score(50, max_count=100)
        score_90 = _frequency_score(90, max_count=100)
        assert score_10 < score_50 < score_90
        # Log scale: gap between 10→50 should be smaller than naive linear
        assert (score_50 - score_10) < 0.5

    def test_zero_max_count_returns_zero(self):
        assert _frequency_score(5, max_count=0) == 0.0

    def test_single_access(self):
        score = _frequency_score(1, max_count=100)
        assert 0.0 < score < 0.5  # log1p(1)/log1p(100) ≈ 0.15


# ── _scope_match_score ────────────────────────────────────────────────────────

class TestScopeMatchScore:
    def test_exact_project_id_match_is_one(self):
        score = _scope_match_score("project", "proj-abc", request_project_id="proj-abc")
        assert score == 1.0

    def test_different_project_id_falls_back_to_hierarchy(self):
        score = _scope_match_score("project", "proj-xyz", request_project_id="proj-abc")
        assert score == 0.70  # "project" in hierarchy

    def test_directory_scope_is_highest(self):
        score = _scope_match_score("directory", None, request_project_id=None)
        assert score == 1.0

    def test_repo_scope(self):
        score = _scope_match_score("repo", None, request_project_id=None)
        assert score == 0.85

    def test_org_scope_is_lowest(self):
        score = _scope_match_score("org", None, request_project_id=None)
        assert score == 0.40

    def test_no_request_project_falls_to_hierarchy(self):
        score = _scope_match_score("project", "proj-1", request_project_id=None)
        assert score == 0.70

    def test_unknown_scope_returns_default(self):
        score = _scope_match_score("unknown_scope", None, request_project_id=None)
        assert score == 0.40


# ── ScoringEngine.score_memories ─────────────────────────────────────────────

class TestScoreMemories:
    def _engine(self, **weight_overrides):
        w = ScoringWeights(**weight_overrides) if weight_overrides else DEFAULT_WEIGHTS
        return ScoringEngine(weights=w)

    def _candidate(self, id="m1", score=0.8, content="test content", scope="project", scope_id="proj-1", memory_type="fact"):
        return FakeVectorResult(
            id=id, content=content, score=score,
            metadata={"memory_type": memory_type, "scope": scope, "scope_id": scope_id, "confidence": 0.8},
        )

    def _meta(self, access_count=0, days_old=1, confidence=0.8):
        return FakeMemory(
            confidence=confidence,
            created_at=_days_ago(days_old),
            access_count=access_count,
        )

    def test_returns_sorted_by_composite_desc(self):
        engine = self._engine()
        candidates = [
            self._candidate("low",  score=0.3),
            self._candidate("high", score=0.9),
            self._candidate("mid",  score=0.6),
        ]
        meta = {
            "low":  self._meta(),
            "high": self._meta(),
            "mid":  self._meta(),
        }
        results = engine.score_memories(candidates, meta, request_project_id=None)
        scores = [r.composite_score for r in results]
        assert scores == sorted(scores, reverse=True)

    def test_composite_in_range(self):
        engine = self._engine()
        results = engine.score_memories(
            [self._candidate()],
            {"m1": self._meta()},
            request_project_id=None,
        )
        assert 0.0 <= results[0].composite_score <= 1.0

    def test_signals_dict_populated(self):
        engine = self._engine()
        results = engine.score_memories(
            [self._candidate()],
            {"m1": self._meta()},
            request_project_id=None,
        )
        assert set(results[0].signals.keys()) == {"similarity", "recency", "confidence", "frequency", "scope_match"}

    def test_source_is_memory(self):
        engine = self._engine()
        results = engine.score_memories(
            [self._candidate()],
            {"m1": self._meta()},
            request_project_id=None,
        )
        assert results[0].source == "memory"

    def test_token_estimate_set(self):
        content = "x" * 400
        engine = self._engine()
        results = engine.score_memories(
            [self._candidate(content=content)],
            {"m1": self._meta()},
            request_project_id=None,
        )
        assert results[0].token_estimate == 100  # 400 // 4

    def test_missing_metadata_uses_defaults(self):
        engine = self._engine()
        # No entry in memory_metadata dict
        results = engine.score_memories(
            [self._candidate()],
            {},
            request_project_id=None,
        )
        assert results[0].composite_score >= 0.0

    def test_frequent_memory_scores_higher_than_rare(self):
        engine = self._engine(similarity=0.0, recency=0.0, confidence=0.0,
                              frequency=1.0, scope_match=0.0)
        candidates = [
            self._candidate("rare",    score=0.0),
            self._candidate("popular", score=0.0),
        ]
        meta = {
            "rare":    self._meta(access_count=1),
            "popular": self._meta(access_count=50),
        }
        results = engine.score_memories(candidates, meta, request_project_id=None)
        popular = next(r for r in results if r.id == "popular")
        rare    = next(r for r in results if r.id == "rare")
        assert popular.composite_score > rare.composite_score

    def test_project_scope_match_boosts_score(self):
        engine = self._engine(similarity=0.0, recency=0.0, confidence=0.0,
                              frequency=0.0, scope_match=1.0)
        candidates = [
            self._candidate("scoped", scope="project", scope_id="proj-abc"),
            self._candidate("org",    scope="org",     scope_id="org-1"),
        ]
        meta = {"scoped": self._meta(), "org": self._meta()}
        results = engine.score_memories(candidates, meta, request_project_id="proj-abc")
        scoped = next(r for r in results if r.id == "scoped")
        org    = next(r for r in results if r.id == "org")
        assert scoped.composite_score > org.composite_score

    def test_empty_candidates_returns_empty(self):
        engine = self._engine()
        results = engine.score_memories([], {}, request_project_id=None)
        assert results == []

    def test_custom_weights_used(self):
        # With similarity weight=1 and all others=0, composite should equal similarity
        engine = self._engine(similarity=1.0, recency=0.0, confidence=0.0,
                              frequency=0.0, scope_match=0.0)
        c = self._candidate(score=0.73)
        results = engine.score_memories([c], {"m1": self._meta()}, request_project_id=None)
        assert abs(results[0].composite_score - 0.73) < 0.001


# ── ScoringEngine.score_graph_facts ──────────────────────────────────────────

class TestScoreGraphFacts:
    def _engine(self):
        return ScoringEngine()

    def _fact(self, uuid="f1", fact="Qdrant stores vectors", valid_at=None):
        return {
            "uuid": uuid,
            "fact": fact,
            "valid_at": valid_at or _now().isoformat(),
            "invalid_at": None,
        }

    def test_returns_sorted_desc(self):
        engine = self._engine()
        facts = [self._fact("f1"), self._fact("f2"), self._fact("f3")]
        access = {"f1": 0, "f2": 50, "f3": 10}
        results = engine.score_graph_facts(facts, access, request_project_id=None)
        scores = [r.composite_score for r in results]
        assert scores == sorted(scores, reverse=True)

    def test_source_is_graph_fact(self):
        engine = self._engine()
        results = engine.score_graph_facts(
            [self._fact()], {}, request_project_id=None
        )
        assert results[0].source == "graph_fact"

    def test_high_access_count_scores_higher(self):
        engine = ScoringEngine(weights=ScoringWeights(
            similarity=0.0, recency=0.0, confidence=0.0,
            frequency=1.0, scope_match=0.0,
        ))
        facts = [self._fact("rare"), self._fact("popular")]
        access = {"rare": 1, "popular": 100}
        results = engine.score_graph_facts(facts, access, request_project_id=None)
        popular = next(r for r in results if r.id == "popular")
        rare    = next(r for r in results if r.id == "rare")
        assert popular.composite_score > rare.composite_score

    def test_invalid_valid_at_handled(self):
        engine = self._engine()
        fact = self._fact(valid_at="not-a-date")
        results = engine.score_graph_facts([fact], {}, request_project_id=None)
        assert results[0].composite_score >= 0.0

    def test_missing_uuid_gets_empty_id(self):
        engine = self._engine()
        fact = {"fact": "some fact", "valid_at": None}  # no uuid key
        results = engine.score_graph_facts([fact], {}, request_project_id=None)
        assert results[0].id == ""

    def test_empty_facts_returns_empty(self):
        engine = self._engine()
        assert engine.score_graph_facts([], {}, request_project_id=None) == []
