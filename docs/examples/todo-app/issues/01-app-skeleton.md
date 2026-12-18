Set up the todo app: a FastAPI service with a health check

Create a minimal FastAPI application that the next issues build on.

Layout:
- `pyproject.toml` declaring the project `todo-app` (Python >= 3.11) with dependencies `fastapi` and `uvicorn`, and a `test` optional-dependency group with `pytest` and `httpx`. Configure pytest with `testpaths = ["tests"]` and `pythonpath = ["."]`.
- `requirements.txt` listing `fastapi`, `uvicorn`, `pytest` and `httpx`, so `pip install -r requirements.txt` gives a working test setup.
- `todo_app/__init__.py` (empty) and `todo_app/main.py` exposing `app = FastAPI(title="Todo")`.
- `GET /health` returns `200` with JSON `{"status": "ok"}`.

Acceptance:
- `tests/test_health.py` checks the health endpoint with FastAPI's `TestClient`.
- The README gains a "Run it" section: `pip install -r requirements.txt` then `uvicorn todo_app.main:app --reload`, and that the app listens on http://127.0.0.1:8000.
