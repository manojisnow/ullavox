# ULLVX-1 implementation

Status: Implemented, pending CI and review
source_sha: 4dca2819d147b2bfb9ef97c56f98c9dc12d65960
approved_plan: 4dca2819d147b2bfb9ef97c56f98c9dc12d65960

## Changes

Added `TrimmedTitleLength` and its stateless Jakarta validator in the controller
DTO package. `RenameRequest.title` retains `@NotBlank` and gains the constraint.
Validation counts Unicode code points after `String.trim()` and rejects counts
above 120 without mutating input. Existing controller, persistence and error
handling remain in use. Updated CONV-2 and the knowledge testing inventory with
inspected-source metadata.

## Acceptance and developer tests

| AC | Added coverage |
| --- | --- |
| AC-1 | Controller accepts short, padded and 120-code-point titles; real-service PATCH test reloads trimmed ASCII and supplementary boundaries. |
| AC-2 | Controller rejects 121-code-point titles with title-keyed 400 errors and no service interactions; persistence reload proves original title survives rejection. |
| AC-3 | Missing, null, empty, space-only and control-whitespace requests return 400 without service interactions; persistence covers null and blank rejection. |
| AC-4 | Valid short and boundary requests for missing IDs retain empty 404 responses; invalid requests reject before lookup. |
| AC-5 | Supplementary and combining-mark boundaries, plus non-ASCII whitespace distinguishing trim from strip. |

Tests added in `ConversationControllerTest` and `ConversationServiceTest`.
No tests or build tools ran here. Supplied baseline Maven/JUnit evidence reports
228 passed, zero failed/skipped at source_sha; changed-code evidence remains
for separate CI.

Remaining checks: separate CI Maven verify, human QE review of coverage and
field-based errors. No additional live-service or frontend manual checks required.
Blockers: none.
