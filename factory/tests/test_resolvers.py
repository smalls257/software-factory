"""Tests for built-in edge condition resolvers."""

import pytest
from factory.pipeline.resolvers import (
    no_error,
    has_error,
    retry_available,
    retry_exhausted,
    gate_passed,
    gate_failed,
    pr_created,
    pr_failed,
    pr_merged,
    classification_is,
    feedback_available,
    feedback_exhausted,
    quality_passed,
    quality_failed,
    quality_retry_available,
    quality_retry_exhausted,
)


class TestErrorResolvers:
    def test_no_error_true(self):
        assert no_error({"error": None}) is True

    def test_no_error_false(self):
        assert no_error({"error": "boom"}) is False

    def test_no_error_missing_key(self):
        assert no_error({}) is True

    def test_has_error(self):
        assert has_error({"error": "boom"}) is True
        assert has_error({}) is False


class TestRetryResolvers:
    def test_retry_available_default_max(self):
        assert retry_available({"attempt": 1}) is True
        assert retry_available({"attempt": 3}) is True
        assert retry_available({"attempt": 4}) is False

    def test_retry_available_custom_max(self):
        check = retry_available.__wrapped__(max_attempts=2)
        assert check({"attempt": 2}) is True
        assert check({"attempt": 3}) is False

    def test_retry_exhausted(self):
        assert retry_exhausted({"attempt": 4}) is True
        assert retry_exhausted({"attempt": 3}) is False


class TestGateResolvers:
    def test_gate_passed(self):
        assert gate_passed({"gate_passed": True}) is True
        assert gate_passed({"gate_passed": False}) is False
        assert gate_passed({}) is False

    def test_gate_failed(self):
        assert gate_failed({"gate_passed": False}) is True
        assert gate_failed({}) is True
        assert gate_failed({"gate_passed": True}) is False


class TestPrResolvers:
    def test_pr_created(self):
        assert pr_created({"pr_url": "http://...", "pr_number": 1}) is True
        assert pr_created({"pr_url": "http://..."}) is False
        assert pr_created({}) is False

    def test_pr_failed(self):
        assert pr_failed({}) is True
        assert pr_failed({"pr_url": "http://...", "pr_number": 1}) is False

    def test_pr_merged(self):
        assert pr_merged({"pr_merged": True}) is True
        assert pr_merged({}) is False


class TestClassifyResolver:
    def test_classification_is(self):
        auto = classification_is("auto_merge")
        assert auto({"pr_classification": "auto_merge"}) is True
        assert auto({"pr_classification": "needs_human_review"}) is False

        human = classification_is("needs_human_review")
        assert human({"pr_classification": "needs_human_review"}) is True
        assert human({}) is True  # default is needs_human_review

    def test_classification_is_handles_none_value(self):
        """pr_classification: None (key present, value null) should default to needs_human_review."""
        human = classification_is("needs_human_review")
        assert human({"pr_classification": None}) is True

        auto = classification_is("auto_merge")
        assert auto({"pr_classification": None}) is False


class TestFeedbackResolvers:
    def test_feedback_available(self):
        assert feedback_available({"feedback_iteration": 0}) is True
        assert feedback_available({"feedback_iteration": 5}) is True
        assert feedback_available({"feedback_iteration": 6}) is False

    def test_feedback_exhausted(self):
        assert feedback_exhausted({"feedback_iteration": 6}) is True
        assert feedback_exhausted({"feedback_iteration": 5}) is False


class TestQualityResolvers:
    def test_quality_passed(self):
        assert quality_passed({"quality_passed": True}) is True
        assert quality_passed({"quality_passed": False}) is False
        assert quality_passed({}) is False

    def test_quality_failed(self):
        assert quality_failed({"quality_passed": False}) is True
        assert quality_failed({}) is True
        assert quality_failed({"quality_passed": True}) is False

    def test_quality_retry_available(self):
        assert quality_retry_available({"quality_attempt": 0}) is True
        assert quality_retry_available({"quality_attempt": 1}) is True
        assert quality_retry_available({"quality_attempt": 2}) is True
        assert quality_retry_available({"quality_attempt": 3}) is False

    def test_quality_retry_available_custom_max(self):
        check = quality_retry_available.__wrapped__(max_retries=1)
        assert check({"quality_attempt": 0}) is True
        assert check({"quality_attempt": 1}) is True
        assert check({"quality_attempt": 2}) is False

    def test_quality_retry_exhausted(self):
        assert quality_retry_exhausted({"quality_attempt": 2}) is False
        assert quality_retry_exhausted({"quality_attempt": 3}) is True
        assert quality_retry_exhausted({}) is False
