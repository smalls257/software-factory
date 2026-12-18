Add a JSON API for todos, stored in SQLite

Build on `todo_app/main.py`. Store todos in SQLite with the standard-library `sqlite3` module (no ORM).

Storage:
- Put storage in `todo_app/store.py`. The database file path comes from the `TODO_DB` environment variable, defaulting to `todo.db` in the working directory. Create the table on first use: `id INTEGER PRIMARY KEY`, `title TEXT NOT NULL`, `done INTEGER NOT NULL DEFAULT 0`, `created_at TEXT NOT NULL`.

Endpoints (JSON bodies; a todo is `{"id": int, "title": str, "done": bool}`):
- `GET /api/todos` → all todos, oldest first.
- `POST /api/todos` with `{"title": "..."}` → `201` and the new todo. A title that is empty after trimming → `422`.
- `PATCH /api/todos/{id}` with `{"done": true|false}` → `200` and the updated todo; unknown id → `404`.
- `DELETE /api/todos/{id}` → `204`; unknown id → `404`.

Acceptance:
- `tests/test_todos_api.py` covers each endpoint, the empty-title `422` and both `404`s. Each test uses its own database file (point `TODO_DB` at pytest's `tmp_path`).
- Keep `tests/test_health.py` passing.
