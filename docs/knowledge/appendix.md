# Source and supporting reference map

Status: Current
Reviewed: 2026-12-09
Reviewed-source: `3b19d8355ebd771aca4539848f631a007a476057`

This is a navigation map, not a second specification. Follow the relevant
[contract](index.md) and inspect bounded source/test ranges.

| Change area | Source entry | Verification entry |
| --- | --- | --- |
| Rename/history | [ConversationController](../../backend/chatapp/src/main/java/com/example/chatapp/controller/ConversationController.java), [ConversationService](../../backend/chatapp/src/main/java/com/example/chatapp/persistence/ConversationService.java) | [ConversationControllerTest](../../backend/chatapp/src/test/java/com/example/chatapp/ConversationControllerTest.java), [ConversationServiceTest](../../backend/chatapp/src/test/java/com/example/chatapp/persistence/ConversationServiceTest.java) |
| Prompt/context | [PersonalizationResolver](../../backend/chatapp/src/main/java/com/example/chatapp/context/PersonalizationResolver.java) | [PersonalizationResolverTest](../../backend/chatapp/src/test/java/com/example/chatapp/context/PersonalizationResolverTest.java) |
| Execution conflicts | [ExecutionCoordinator](../../backend/chatapp/src/main/java/com/example/chatapp/context/ExecutionCoordinator.java) | [ExecutionCoordinatorTest](../../backend/chatapp/src/test/java/com/example/chatapp/context/ExecutionCoordinatorTest.java) |
| Project/data operations | [MemoryService](../../backend/chatapp/src/main/java/com/example/chatapp/memory/MemoryService.java) | [MemoryServiceIntegrationTest](../../backend/chatapp/src/test/java/com/example/chatapp/memory/MemoryServiceIntegrationTest.java) |
| Research evidence | [AgentExecutionService](../../backend/chatapp/src/main/java/com/example/chatapp/agent/AgentExecutionService.java) | [AgentExecutionServiceTest](../../backend/chatapp/src/test/java/com/example/chatapp/agent/AgentExecutionServiceTest.java) |
| Schema changes | [SchemaMigrator](../../backend/chatapp/src/main/java/com/example/chatapp/config/SchemaMigrator.java) | [SchemaMigratorTest](../../backend/chatapp/src/test/java/com/example/chatapp/config/SchemaMigratorTest.java) |

## Supporting reading

[Preferences/project user guide](../local-memory.md),
[search integration reference](../parallel-search.md),
[upgrade compatibility](../rename-compatibility.md),
[frontend guide](../../frontend/README.md).
These supporting pages do not supersede current contracts. Detailed supporting
and historical references may be available only in the full repository; the
agent manifest identifies exactly which files its bounded snapshot contains.

For rationale, use [decision records](decisions/index.md). For earlier designs,
validation records and releases, use [history](../history/index.md). Setup and
personal operator notes are outside this knowledge graph.
