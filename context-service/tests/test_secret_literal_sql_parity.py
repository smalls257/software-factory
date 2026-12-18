"""Migration 061's SQL decides what counts as a literal secret exactly as secret_literal_problem does.

Violation prevented: Silent Fallback. If the two disagreed, the service could boot past a key the API
would refuse, or refuse to boot over a model id the API allows. The SQL functions are lifted out of the
migration file itself, so the test cannot pass against a copy.
"""
import re

import asyncpg
import pytest
import pytest_asyncio

from src.core.env_allowlist import unlisted_literal_problem
from src.core.secret_refs import secret_literal_problem
from tests.test_secret_migrations import MIGRATIONS
from tests.test_secret_refs_opaque_keys import FAKE_KEYS, REAL_SHAPED_MODEL_IDS

from .conftest import DB_URL

_FUNCTIONS = re.compile(r"CREATE OR REPLACE FUNCTION pg_temp\.(?:is_secret_literal|non_secret_key|opaque_key|entropy_bits)\(.*?\$\$;", re.S)
_SAMPLES = [
    *REAL_SHAPED_MODEL_IDS, *FAKE_KEYS.values(),
    "local", "secret://model_api_key", "http://llama:8080/v1", "ghp_" + "a1" * 18, "Bearer " + "x9" * 20,
    "-----BEGIN PRIVATE KEY-----", "plain-value", "", "hunter2-value",
    "postgres://app:s3cr3t@db.internal:5432/app", "ssh://git@github.com/acme/app.git",
    "https://h/p?api_key=abc", "https://h/p?page=2", "https://h/v1?access_token=abcdef", "https://h/v1?api-key=abcdef",
    "https://h/v1?key=abcdef", "https://h/cb#access_token=abcdef", "postgres://u:pa/ss@h/db", "postgres://u:pa#ss@h/db",
    "1", "true", "FALSE", "Yes", "on", "off", "https://h:8080/x/@scope/pkg", "https://h/v1?monitor=1&author=ann",
]


@pytest_asyncio.fixture
async def sql_rule():
    connection = await asyncpg.connect(DB_URL)
    migration = next(MIGRATIONS.glob("061_*.sql")).read_text()
    functions = _FUNCTIONS.findall(migration)
    assert len(functions) == 4, "061 must define entropy_bits, opaque_key, non_secret_key and is_secret_literal"
    for function in functions:
        await connection.execute(function)
    try:
        yield connection
    finally:
        await connection.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("key", ["NOTE", "CLAUDE_CODE_USE_API_KEY", "PI_MODEL", "MODEL_API_KEY", "PI_FOO", "CUSTOM_VAR", "LLM_BASE_URL", "User-Agent", "authorization", "Proxy-Authorization", "DB_PASSWD", "SERVICE_AUTH", "PRIVATE_KEY_PEM", "Cookie"])
async def test_sql_and_python_agree_on_every_sample(sql_rule, key):
    disagreements = []
    for value in _SAMPLES:
        sql_says = await sql_rule.fetchval("SELECT pg_temp.is_secret_literal($1, to_jsonb($2::text))", key, value)
        write_time_refuses = secret_literal_problem(key, value) is not None or unlisted_literal_problem(key, value) is not None
        if sql_says != write_time_refuses:
            disagreements.append(f"{key}: sample of length {len(value)} starting {value[:4]!r}")
    assert disagreements == []


@pytest.mark.asyncio
@pytest.mark.parametrize("key,value", [("PI_FOO", "hunter2hunter2"), ("CUSTOM_VAR", "correct-horse")])
async def test_a_plain_value_on_an_unlisted_key_is_a_leftover(sql_rule, key, value):
    assert await sql_rule.fetchval("SELECT pg_temp.is_secret_literal($1, to_jsonb($2::text))", key, value) is True
