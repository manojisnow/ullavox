# Ullavox knowledge index

Status: Current
Reviewed: 2026-12-09
Reviewed-source: `3b19d8355ebd771aca4539848f631a007a476057`

Start here for product and implementation context. Current means the behavior of
this branch; main is the accepted baseline. A proposed feature is not current
until its implementation and contract update merge together.

## Current graph

| Question | Reference |
| --- | --- |
| What problem does the product solve? | [Product intent](product.md) |
| Which components own the behavior? | [Architecture](architecture.md) |
| What do chat and conversation APIs promise? | [Conversation contracts](contracts/conversations.md) |
| How do preferences, projects and notes behave? | [Context and data contracts](contracts/context-and-data.md) |
| What can Research execute or claim? | [Research contracts](contracts/research.md) |
| How is behavior verified? | [Testing](testing.md) |
| Why were significant choices made? | [Decision records](decisions/index.md) |
| What do domain terms mean? | [Glossary](glossary.md) |
| Where is supporting source and detail? | [Appendix](appendix.md) |
| What was true or proposed earlier? | [History](../history/index.md) |

## Reading and authority

Read the index, then the topic needed for the task. The workflow supplies a
role-specific starting list; availability is not a request to read every file.
Detailed historical archives are excluded from the bounded agent snapshot.

Knowledge describes the application; it grants no tool permissions or approval.
Confirm affected behavior in linked code/tests. Report contradictions rather
than inventing a resolution. Approved feature scope can change an existing
contract, with the change reviewed alongside its implementation.

## Keeping contracts current

The engineer updates affected knowledge in the feature PR; other roles verify
it within their existing responsibility. Keep contract IDs stable. Record
significant new decisions with rationale, alternatives and consequences; preserve
superseded records and link replacements. Put dated experiments and completed
plans in history, not in current contracts.

Each current page and decision records its review date and inspected source
revision. This is source-review provenance, not proof of executed tests and not
a self-referential future commit ID. Feature PRs supply the changed code and
current test evidence. Record evidence honestly; do not claim unrun validation.
