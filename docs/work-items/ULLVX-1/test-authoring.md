# ULLVX-1 test authoring

source_sha: acb7ebadbe2be0e752434157a5ccb89400791064

Existing tests adequately cover the approved rename scope. No Java changes or additional tests are needed. Source inspection found no contradiction requiring a failing acceptance test.

Paths below are relative to `backend/chatapp/src/test/java/com/example/chatapp/`.

| AC / TC | Existing class and method | Coverage |
| --- | --- | --- |
| AC-1 / TC-01 | `ConversationControllerTest.rename_acceptsTrimmedCodePointBoundaries` | Short, 120-code-point and padded titles; summary ID/title and exact delegation. |
| AC-2, AC-3 / TC-02, TC-03 | `ConversationControllerTest.rename_rejectsInvalidTitlesBeforeServiceInvocation` | 121-code-point, missing, null, empty and blank inputs; title-keyed nonempty errors; zero service interactions. |
| AC-4 / TC-04 | `ConversationControllerTest.rename_missingAtValidBoundaries_returnsEmptyNotFound` | Valid short/120 titles return empty 404. Rejection test also checks invalid input against missing IDs. |
| AC-1, AC-2, AC-5 / TC-05 | Both boundary and rejection methods above | Supplementary and combining-character boundaries; padding; preserved U+2003 distinguishes trim from strip. |
| AC-1, AC-2, AC-3, AC-5 / TC-06 | `persistence.ConversationServiceTest.rename_patchPersistsTrimmedBoundariesAndPreservesTitleOnRejection` | Real-service PATCH, trimmed ASCII/supplementary boundaries, flush/clear/reload; independently restored Original survives oversized/null/blank rejection. |

Fixtures use mocked services or isolated SQLite, without model/API calls. No tests were executed here. Supplied passing baseline evidence covers revision `4dca2819d147b2bfb9ef97c56f98c9dc12d65960`, not this assigned source; current execution awaits CI.

Manual cases: none needed for this backend-only scope. Human QE review of CI and field-error readability remains pending.
