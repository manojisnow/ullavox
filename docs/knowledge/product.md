# Product intent

Status: Current
Reviewed: 2026-12-09
Reviewed-source: `3b19d8355ebd771aca4539848f631a007a476057`

Ullavox is a local chat application for continuing conversations, organizing
explicit project knowledge and conducting bounded research. Users choose their
model and control what context or files are supplied.

## Intent and scope

- **P-1:** Continuity. preserve conversations, settings and explicit notes across
  restarts. Switching models continues the conversation.
- **P-2:** Control. make preferences/project context optional and expose what was
  included or omitted. Do not silently infer personal traits or saved notes.
- **P-3:** Bounded research. show actual tool steps and evidence. A returned answer
  is not independent proof of factual correctness.
- **P-4:** Local ownership. support one local installation without an account UI.
  Internal ownership is a data boundary, not authentication for public hosting.

Ask returns ordinary chat replies, optionally streamed. Research is the UI name
for a durable application Agent task that can use retained text files and
permitted web tools. These application tasks are distinct from the repository's
delivery agents that prepare specifications and PRs.

## Principal journeys

1. Start/resume a conversation, choose a model, ask and continue.
2. Optionally save preferences and group chats into projects with explicit notes.
3. Attach supported text files, inspect scope, run Research and inspect evidence.
4. Review saved context and inclusion flags; clear/delete the relevant data when
   needed. Resetting chat history does not delete independent saved notes.

Local storage and local inference are separate choices. A selected cloud model
receives included task/context data; enabled web tools receive generated queries.
The application currently has no shared-server login protection.

See [contracts](contracts/context-and-data.md), [research limits](contracts/research.md)
and the [glossary](glossary.md). Product boundaries here describe current behavior,
not an approved roadmap for accounts, semantic retrieval or arbitrary execution.

## Evidence

[Root feature guide](../../README.md),
[ChatService](../../backend/chatapp/src/main/java/com/example/chatapp/service/ChatService.java),
[AgentOrchestrator](../../backend/chatapp/src/main/java/com/example/chatapp/agent/AgentOrchestrator.java),
[MemoryService](../../backend/chatapp/src/main/java/com/example/chatapp/memory/MemoryService.java).
