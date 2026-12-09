# ADR-0004: runtime and verification baseline

Status: Accepted
Reviewed: 2026-12-09
Reviewed-source: `3b19d8355ebd771aca4539848f631a007a476057`

## Context and decision

Use the implemented Java 25/Spring Boot backend and Node 24 React/Vite frontend,
with Maven verification, frontend tests/build and Docker smoke evidence. Keep
version compatibility workarounds and test exclusions explicit in their source
configuration. Development delivery uses separate secret-free application CI.

## Alternatives and consequences

A newer runtime is not automatically a supported upgrade; dependency compatibility
must be verified together. A historical green run does not prove a new revision.
Mocked acceptance tests isolate behavior from live model/provider availability;
real provider/browser checks remain separate evidence with stated limitations.
A green quality gate does not mean every non-failing warning disappeared.

## Evidence and related knowledge

[Backend POM](../../../backend/chatapp/pom.xml), [frontend manifest](../../../frontend/package.json),
[repository CI](../../../.github/workflows/ci.yml),
[upgrade record](../../history/framework-upgrade.md), [testing contracts](../testing.md).
