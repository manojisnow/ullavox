# Architecture and responsibilities

Status: Current
Reviewed: 2026-12-09
Reviewed-source: `3b19d8355ebd771aca4539848f631a007a476057`

The React/Vite client calls the Spring Boot backend. The packaged application
serves the built frontend from the same origin. The backend persists to SQLite
and uses Ollama for model inference. See [product intent](product.md).

| Area | Responsibility and entry points |
| --- | --- |
| API | controller package: chat, SSE, conversations and application Agent runs; memory/MemoryController exposes preferences/projects/notes |
| Chat | service/ChatService selects engines, coordinates execution and resolves context |
| Models | engine/ChatEngine and OllamaChatEngine handle model requests and chat tool loops |
| Research | agent/AgentOrchestrator accepts/schedules tasks; AgentExecutionService performs bounded work; AgentRunService persists lifecycle and evidence |
| Context | context/PersonalizationResolver assembles enabled inputs; ExecutionCoordinator protects live work and referenced context |
| Persistence | persistence entities/repositories and JpaChatContextService preserve chat state; memory/MemoryService owns preferences, projects and notes |
| Tools | tool/ToolRegistry selects configured search/fetch tools; provider clients enforce their bounds |
| Migration | config/SchemaMigrator and versioned Java migrations establish supported schemas before validation |

## Important flows

**Ask:** validated request → ChatService reserves execution → shared context
resolution → selected ChatEngine → persisted reply → execution cleanup. Streaming
uses a separate HTTP controller but shares context/persistence responsibilities.

**Research:** validated request → owner-scoped acceptance and durable run → async
execution with context resolved at start → tools/evidence/draft review → terminal
result and cleanup. Browser polling does not start another task.

**Saved context:** preference/project/explicit-note selection → bounded prompt
allocation → a frozen execution snapshot and context-use record. Ownership and
active references also govern destructive mutations.

## Constraints

One application process per database is the supported operating boundary.
In-memory execution coordination is not a distributed lock. Keep model work
outside privileged delivery-controller execution; application runtime and
repository delivery automation are separate systems.

See [data contracts](contracts/context-and-data.md), [research lifecycle](contracts/research.md)
and [decisions](decisions/index.md).

## Evidence

[Backend source](../../backend/chatapp/src/main/java/com/example/chatapp),
[frontend entry](../../frontend/src/App.jsx), [ChatService](../../backend/chatapp/src/main/java/com/example/chatapp/service/ChatService.java),
[AgentOrchestrator](../../backend/chatapp/src/main/java/com/example/chatapp/agent/AgentOrchestrator.java),
[ExecutionCoordinator](../../backend/chatapp/src/main/java/com/example/chatapp/context/ExecutionCoordinator.java),
[SchemaMigrator](../../backend/chatapp/src/main/java/com/example/chatapp/config/SchemaMigrator.java).
