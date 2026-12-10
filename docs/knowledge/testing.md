# Verification contracts

Status: Current
Reviewed: 2026-12-09
Reviewed-source: `4dca2819d147b2bfb9ef97c56f98c9dc12d65960`

Verification demonstrates the behavior actually exercised at the recorded
revision. Historical test counts, model answers and screenshots are not proof
that the current branch passes. See [history](../history/index.md).

## Current gates

| Scope | Command and prerequisites |
| --- | --- |
| Backend | Java 25; mvn -f backend/pom.xml clean verify; Docker for Testcontainers |
| Frontend | Node 24; npm ci, npm test -- --coverage, npm run build in frontend/ |
| Delivery/knowledge contracts | python3 -m unittest discover -s Scripts/delivery -p 'test_*.py' |
| Knowledge graph | python3 Scripts/delivery/knowledge.py . |
| Distribution smoke | Existing CI builds the Docker image and checks application health |

Maven verify runs configured tests, formatting and static-analysis gates. JaCoCo
requires a 0.90 line covered ratio for the configured bundle after explicit
exclusions. PMD's configured violations are non-failing; do not report all static
warnings eliminated just because verify passes. Frontend coverage uses its own
configured thresholds.

## Evidence rules

The delivery validator requires successful Maven execution and complete JUnit
XML, preserves passing baseline case identities and binds reports to exact source
and the validation profile. An interrupted or empty test run cannot pass. Read
actual reports and affected test source when mapping acceptance criteria.

New backend acceptance tests use existing JUnit/Mockito patterns and disposable
storage/container fixtures. They must not require live model or paid-provider
calls. A mocked test does not establish real provider/model behavior.

Live model/provider and browser checks are explicit supplementary acceptance,
recorded with revision, exercised scenarios and limitations. Use disposable data;
existing user data is not a test fixture. Feature PRs disclose manual cases before
human QE signoff. Relevant contract/decision updates are reviewed with code.

## Rename coverage

`ConversationControllerTest` covers CONV-2 with standalone MockMvc, a Jakarta
validator, existing exception advice and a mocked service. Cases cover 120/121
code-point boundaries, padding, supplementary characters, combining marks,
`trim()` versus `strip()`, empty values and validation before lookup.
`ConversationServiceTest` uses the existing isolated SQLite fixture with real
controller/service calls, flushing and clearing before reloading persisted titles.
Execution results belong to revision-bound CI evidence, not this coverage inventory.

## Evidence

[Backend POM](../../backend/chatapp/pom.xml), [parent quality configuration](../../backend/pom.xml),
[frontend test configuration](../../frontend/vite.config.js),
[repository CI](../../.github/workflows/ci.yml),
[delivery validation](../../Scripts/delivery/ci.py),
[regression locations](appendix.md).
