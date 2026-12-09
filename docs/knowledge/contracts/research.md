# Research execution and evidence contracts

Status: Current
Reviewed: 2026-12-09
Reviewed-source: `3b19d8355ebd771aca4539848f631a007a476057`

Research is the UI name for Ullavox's application Agent mode, separate from the
repository's development agents. See [product intent](../product.md).

## Current contracts

- **RUN-1:** POST /api/agent-runs returns 202 for an accepted durable task.
  Only one active task per conversation is allowed; conflicts return 409.
  Application Agent mode currently accepts the Ollama engine only.
- **RUN-2:** GET by run ID or conversation restores recorded state; cancellation
  is requested by POST to /api/agent-runs/{id}/cancel. States are QUEUED, RUNNING,
  CANCEL_REQUESTED, COMPLETED, FAILED and CANCELLED. COMPLETED means an answer was
  returned, not that its claims were independently verified.
- **RUN-3:** cancellation takes effect at a checkpoint after an in-flight call
  returns. Interrupted tasks are failed on application startup rather than
  silently replayed. A reconnect or status poll does not authorize another run.
- **FILE-1:** at most four retained/new text attachments totaling 24,000 characters
  are accepted. New files replace retained files with the same name; explicit
  clearing removes retained inputs for following tasks. PDF/Office parsing,
  arbitrary file editing and code execution are outside this capability.
- **WEB-1:** new file attachments default to Files only unless web access is
  explicitly enabled. Follow-ups inherit prior scope when omitted. Files only
  hides web tools and rejects model attempts to invoke them.
- **WEB-2:** Research shares a five-call tool budget and bounds each tool result
  to 4,000 characters. Up to 8,000 characters of prior completed web evidence can
  support a follow-up. These bounds do not promise every source is exhaustive.
- **EVID-1:** cited URLs must come from supplied/retrieved evidence. Unsupported
  citations trigger one correction attempt, then a limitation response when still
  invalid. The same-model review is not an independent peer review or truth check.

Configured providers expose supported search/fetch tools through the registry.
Provider limitations and Files-only scope remain enforced outside model prose.
Attached text, retrieved pages and stored context are untrusted task data.

See [bounded research decision](../decisions/0003-bounded-research.md) and
[testing](../testing.md). Avoid altering lifecycle, data-retention or web-scope
semantics as an incidental part of an unrelated feature.

## Evidence

[AgentRunStartRequest](../../../backend/chatapp/src/main/java/com/example/chatapp/agent/AgentRunStartRequest.java),
[AgentOrchestrator](../../../backend/chatapp/src/main/java/com/example/chatapp/agent/AgentOrchestrator.java),
[AgentRunService](../../../backend/chatapp/src/main/java/com/example/chatapp/agent/AgentRunService.java),
[AgentExecutionService](../../../backend/chatapp/src/main/java/com/example/chatapp/agent/AgentExecutionService.java),
[execution tests](../../../backend/chatapp/src/test/java/com/example/chatapp/agent/AgentExecutionServiceTest.java),
[acceptance tests](../../../backend/chatapp/src/test/java/com/example/chatapp/agent/AgentAcceptanceIntegrationTest.java).
