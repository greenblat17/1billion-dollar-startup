---
name: prepare-to-assist-me
description: >-
  Load the Speaky documentation and source code relevant to the user's task.
  Use when asked to prepare to assist, read the project docs, or get context
  on the Speaky Telegram bot.
---

# Prepare to assist me

Read the governing instructions and follow the task through the relevant
documentation, source code, and tests.

1. For the new Speaky, start with `speaky/AGENTS.md` and `speaky/docs/README.md`.
2. Read the relevant sections of Product and the component specifications
   listed in the index. Use SP-00 to locate the owner of a requirement.
3. Use `speaky/README.md` for local setup and verification. For Core or Agent
   work, open the component README, follow the relevant entry points into
   the source, and read the related tests. Check the Core and Agent OpenAPI
   contracts when the task crosses their HTTP boundary.
4. For a task on the previous implementation, start with `legacy/AGENTS.md`
   and follow its documentation map.

If the user asks only for preparation, report which paths and requirements
you verified and any gaps that affect the next task.
