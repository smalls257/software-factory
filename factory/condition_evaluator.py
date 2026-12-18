from __future__ import annotations

from typing import Any

from factory.pipeline import resolvers as _resolvers

# seed_blueprints.py serialises edges as {"<resolver_name>": True} (the resolver
# function's __name__ becomes the condition key). Build a name→callable lookup so
# evaluate_condition can dispatch those entries without each blueprint having to
# encode field/op metadata. Module-level pure-Python build keeps this safe to
# import from the Temporal sandbox.
_NAMED_RESOLVERS: dict[str, Any] = {
    name: obj
    for name in dir(_resolvers)
    if not name.startswith("_")
    and callable(obj := getattr(_resolvers, name))
}


def evaluate_condition(condition: dict, state: Any) -> bool | None:
    if "always" in condition:
        return True

    if "field" in condition:
        return _evaluate_field(condition, state)

    if "and" in condition:
        results = [evaluate_condition(c, state) for c in condition["and"]]
        if None in results:
            return None
        return all(results)

    if "or" in condition:
        results = [evaluate_condition(c, state) for c in condition["or"]]
        if None in results:
            return None
        return any(results)

    if "description" in condition:
        return None

    # Resolver-name form: {"<resolver>": True}. Required because seed_blueprints
    # writes edges in this shape (factory/scripts/seed_blueprints.py:_edge_to_dict)
    # and the standard pipeline graph relies on named resolvers, not field/op
    # primitives. Without this branch every coder→quality edge fails at runtime.
    if len(condition) == 1:
        name, val = next(iter(condition.items()))
        if val is True and name in _NAMED_RESOLVERS:
            return bool(_NAMED_RESOLVERS[name](state))

    return False


def _contains(value: Any, expected: Any) -> bool:
    return isinstance(value, (str, list)) and expected in value


def _is_empty(value: Any, _expected: Any) -> bool:
    if isinstance(value, (str, list)):
        return len(value) == 0
    return value is None


_FIELD_OPS = {
    "eq": lambda v, e: v == e,
    "neq": lambda v, e: v != e,
    "gt": lambda v, e: v is not None and v > e,
    "gte": lambda v, e: v is not None and v >= e,
    "lt": lambda v, e: v is not None and v < e,
    "lte": lambda v, e: v is not None and v <= e,
    "is_null": lambda v, _e: v is None,
    "is_not_null": lambda v, _e: v is not None,
    "contains": _contains,
    "not_contains": lambda v, e: not _contains(v, e),
    "is_empty": _is_empty,
    "is_not_empty": lambda v, e: not _is_empty(v, e),
}


def _evaluate_field(condition: dict, state: Any) -> bool:
    op_fn = _FIELD_OPS.get(condition["op"])
    if op_fn is None:
        return False
    value = _get_state_value(state, condition["field"])
    expected = _expected_operand(condition, state)
    return bool(op_fn(value, expected))


def _get_state_value(state: Any, field: str) -> Any:
    if isinstance(state, dict):
        return state.get(field)
    return getattr(state, field, None)


def _expected_operand(condition: dict, state: Any) -> Any:
    """The right-hand side of a field predicate: a literal, or another state field.

    Raises rather than defaulting when other_field names something absent. Two
    absent fields both read as None, so a silent default would make a typo'd
    field name evaluate as "they match" and route the run down a branch nobody
    authored.
    """
    if "other_field" not in condition:
        return condition.get("value")
    if "value" in condition:
        raise ValueError(
            f"condition on field {condition['field']!r} sets both 'value' and "
            "'other_field' — they are mutually exclusive right-hand sides"
        )
    other = condition["other_field"]
    if not _state_has_field(state, other):
        raise ValueError(
            f"condition on field {condition['field']!r} references other_field "
            f"{other!r}, which is not present in run state"
        )
    return _get_state_value(state, other)


def _state_has_field(state: Any, field: str) -> bool:
    if isinstance(state, dict):
        return field in state
    return hasattr(state, field)
