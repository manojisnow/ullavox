# ADR-0001: local storage and ownership

Status: Accepted
Reviewed: 2026-12-09
Reviewed-source: `3b19d8355ebd771aca4539848f631a007a476057`

## Context and decision

Ullavox needs durable chat and explicit project knowledge without requiring an
account service. Use SQLite with one internal local owner, explicit versioned
migration and owner-scoped access. Operate one application process per database.

## Alternatives and consequences

External memory/database services and a hosted account system are outside the
implemented scope. Internal ownership prepares a data boundary without claiming
to authenticate HTTP clients. In-process coordination is insufficient for a
multi-process deployment. Data changes need migration/regression evidence and a
backup-based rollback, not assumptions that old binaries understand new schemas.

## Evidence and related knowledge

[SchemaMigrator](../../../backend/chatapp/src/main/java/com/example/chatapp/config/SchemaMigrator.java),
[CurrentUserResolver](../../../backend/chatapp/src/main/java/com/example/chatapp/memory/CurrentUserResolver.java),
[original study](../../history/local-memory-feasibility.md).
See [data contracts](../contracts/context-and-data.md) and [architecture](../architecture.md).
