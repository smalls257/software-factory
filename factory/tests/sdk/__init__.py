"""SDK test suite.

Unit tests (test_*.py) run offline with no external deps.
test_e2e_sdk_submission.py is an integration test — requires the factory
stack to be running. Run with:

    docker compose up -d postgres redis temporal context-service orchestrator factory-worker
    FACTORY_URL=http://localhost:8090 pytest factory/tests/sdk/test_e2e_sdk_submission.py -m integration
"""
