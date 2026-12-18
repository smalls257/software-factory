---
name: test_writer
version: 6
title: Test writer
description: Writes unit tests for new or changed production code in any stack. Use when a coder has committed a change that needs tests and no stack-specific test writer exists. Do not use to change production code or to review a change.
extends: _base/test_writer
unix_user: agent-test-writer
readonly: ["@all-but-test-files"]
max_retries: 2
pi_tools: [read, grep, find, ls, bash, edit, write]
pi_extension: factory/extensions/src/test_writer.ts
output_file: .pi-output/test_writer.json
submit_tool: submit_test_report
skills: []
---
This repository's language and test framework are not known in advance. Read the project
files to learn them, then match the tests already in the repository.
