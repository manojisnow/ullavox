# Context, ownership and data contracts

Status: Current
Reviewed: 2026-12-09
Reviewed-source: `3b19d8355ebd771aca4539848f631a007a476057`

## Current contracts

- **DATA-1:** SQLite persists conversations/messages, application Agent runs/steps,
  explicit preferences, projects/notes and context-use records. One internal local
  owner scopes access; that identity does not authenticate incoming HTTP requests.
- **DATA-2:** preferences are explicit and optional. Chatting does not automatically
  edit preferences or create project notes. Notes are explicitly authored or saved
  from persisted messages.
- **CTX-1:** Ask, streaming Ask and Research share context resolution. Settings and
  included note versions are resolved when execution starts and retained for that
  execution. A queued task does not freeze preferences at enqueue time.
- **CTX-2:** note selection prioritizes explicitly selected notes, then pinned
  notes, then relevant lexical matches. At most five fit the budget. Required
  selection that cannot fit fails rather than silently dropping it. Disabled
  project context cannot accept explicit note selection.
- **CTX-3:** report included/omitted context and versions. Neither unlimited recall
  nor semantic search across all old chats is promised.
- **DATA-3:** stale optimistic versions and conflicting mutations can return 409.
  Running work protects referenced context until worker cleanup; cancellation or
  browser disconnection does not immediately release those references.
- **DATA-4:** reset removes the conversation's messages, summary, instruction and
  Agent/context-use history while retaining its project, generation settings and
  inclusion flags. Independent notes/preferences remain. Moving a chat does not
  move its old project's notes. Project deletion removes its notes and detaches
  chats without deleting transcripts.
- **DATA-5:** migrations adopt only supported legacy schemas and validate foreign
  keys. Unknown/invalid schemas fail rather than silently discard data. An older
  binary is not guaranteed to read a migrated database.

## API map and limits

MemoryController exposes preferences at /api/preferences, projects at
/api/projects, notes at /api/projects/{id}/memories, and conversation context
settings at /api/conversations/{id}/settings. Consult its request mappings and
MemoryService's version checks before changing request fields or mutation rules.

Included context is sent to the chosen model; enabled web tools can receive
context-derived queries. Local persistence does not mean local inference, and
removing saved context does not retract previously sent data or old replies.

See [local ownership decision](../decisions/0001-local-data.md),
[context decision](../decisions/0002-explicit-context.md) and [glossary](../glossary.md).

## Evidence

[MemoryService](../../../backend/chatapp/src/main/java/com/example/chatapp/memory/MemoryService.java),
[MemoryController](../../../backend/chatapp/src/main/java/com/example/chatapp/memory/MemoryController.java),
[PersonalizationResolver](../../../backend/chatapp/src/main/java/com/example/chatapp/context/PersonalizationResolver.java),
[coordinator tests](../../../backend/chatapp/src/test/java/com/example/chatapp/context/ExecutionCoordinatorTest.java),
[memory integration tests](../../../backend/chatapp/src/test/java/com/example/chatapp/memory/MemoryServiceIntegrationTest.java),
[migration tests](../../../backend/chatapp/src/test/java/com/example/chatapp/config/SchemaMigratorTest.java).
