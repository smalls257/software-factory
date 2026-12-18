---
name: pull_request_reviewer
version: 3
title: Pull request reviewer
description: Reviews a pull request diff against its ticket and POLICIES.md and returns structured findings. Use when a change is ready for a correctness and policy review. Do not use to write or fix code.
extends: _base/pull_request_reviewer
unix_user: agent-reviewer
readonly: false
max_retries: 2
pi_tools: [read, grep, find, ls]
pi_extension: factory/extensions/src/reviewer.ts
output_file: .pi-output/reviewer.json
submit_tool: submit_review
skills: []
output_schema: {"type": "object", "required": ["verdict", "summary", "comments", "blocking_questions"], "properties": {"verdict": {"description": "approve: no blocking issues. request_changes: blocking issues found. needs_info: cannot review without more context.", "anyOf": [{"const": "approve", "type": "string"}, {"const": "request_changes", "type": "string"}, {"const": "needs_info", "type": "string"}]}, "summary": {"maxLength": 2000, "description": "2\u20134 sentence narrative explaining what you reviewed and why you reached your verdict.", "type": "string"}, "comments": {"description": "Inline review comments. Empty array if verdict is approve.", "type": "array", "items": {"type": "object", "required": ["file", "line", "message", "fix_by"], "properties": {"file": {"description": "File path relative to the repository root.", "type": "string"}, "line": {"description": "Line number in the file (must be in the diff).", "type": "integer"}, "message": {"description": "Concise description of the issue. One sentence.", "type": "string"}, "fix_by": {"type": "string", "enum": ["code", "tests"], "description": "Who must act on this comment: tests when it asks for tests to be added or changed (even when it points at the untested code file), code otherwise."}}}}, "blocking_questions": {"description": "Questions for the author. Non-empty only when verdict is needs_info.", "type": "array", "items": {"type": "string"}}}}
---
When the repository has no POLICIES.md, also check that new public behavior is covered by a
test and that business logic is not mixed into request-handling code.
