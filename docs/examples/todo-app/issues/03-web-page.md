Add a web page to use the todo list in a browser

Serve an HTML page at `GET /` that uses the storage from `todo_app/store.py`. No JavaScript build step: render the page on the server and use plain HTML forms.

The page:
- Title "Todo", a text input and an "Add" button that submits `POST /todos` (form field `title`), then redirects back to `/` (`303`).
- Lists every todo, oldest first. Each row shows the title, struck through when done, a "Done"/"Undo" button that submits `POST /todos/{id}/toggle`, and a "Delete" button that submits `POST /todos/{id}/delete`. Both redirect back to `/` (`303`).
- An empty title is ignored (redirect without adding). An unknown id returns `404`.
- Escape todo titles so HTML in a title is shown as text.
- A few lines of inline CSS so it is readable: centered column, max width about 32rem, system font.

Acceptance:
- `tests/test_web_page.py` uses `TestClient` to add a todo through the form, see it on the page, toggle it, delete it, and checks that a title like `<b>x</b>` is escaped.
- The JSON API and its tests keep passing. Add `python-multipart` to the dependencies (FastAPI needs it for forms).
