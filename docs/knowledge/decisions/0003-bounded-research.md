# ADR-0003: bounded durable Research

Status: Accepted
Reviewed: 2026-12-09
Reviewed-source: `3b19d8355ebd771aca4539848f631a007a476057`

## Context and decision

Research can outlive an HTTP connection and must expose actual work and evidence.
Persist its lifecycle and run bounded tool/model work asynchronously. Enforce
Files-only scope outside model instructions, retain bounded evidence for follow-ups
and check cited URLs against actual supplied/retrieved sources.

## Alternatives and consequences

An unbounded autonomous loop or arbitrary code/file execution is outside the
current Research capability. The draft review uses the same model; this does not
establish independent verification. Cancellation waits for a checkpoint, so
cancel-requested differs from stopped. Server interruption becomes a recorded
failure rather than automatic model-call replay.

## Evidence and related knowledge

[AgentOrchestrator](../../../backend/chatapp/src/main/java/com/example/chatapp/agent/AgentOrchestrator.java),
[AgentExecutionService](../../../backend/chatapp/src/main/java/com/example/chatapp/agent/AgentExecutionService.java),
[AgentRunService](../../../backend/chatapp/src/main/java/com/example/chatapp/agent/AgentRunService.java),
[Research contract](../contracts/research.md), [search reference](../../parallel-search.md).
