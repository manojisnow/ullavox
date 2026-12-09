# ADR-0002: explicit saved context

Status: Accepted
Reviewed: 2026-12-09
Reviewed-source: `3b19d8355ebd771aca4539848f631a007a476057`

## Context and decision

Users need useful continuity with control over what becomes durable knowledge.
Keep preferences and project notes explicit. Resolve enabled inputs centrally for
Ask, streamed Ask and Research, with bounded note selection and recorded versions.
Freeze each execution's resolved context and protect its references until cleanup.

## Alternatives and consequences

Automatic trait extraction, embeddings, an external memory service and browser-
assembled context are outside this implementation. Lexical matching is bounded
and can miss vaguely phrased recall; explicit selection remains available.
Deleting a source conversation removes provenance links without deleting the
independent note. Context changes affect later executions, not a running snapshot.

## Evidence and related knowledge

[PersonalizationResolver](../../../backend/chatapp/src/main/java/com/example/chatapp/context/PersonalizationResolver.java),
[ExecutionCoordinator](../../../backend/chatapp/src/main/java/com/example/chatapp/context/ExecutionCoordinator.java),
[earlier implementation plan](../../history/local-memory-implementation-plan.md).
See [context contracts](../contracts/context-and-data.md) and [glossary](../glossary.md).
