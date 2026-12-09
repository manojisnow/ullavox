# ULLVX-1 decisions

source_sha: 0fb664dbd499608571d5a681ad9c26cdba33045a

| Decision | Basis and rationale |
| --- | --- |
| Propose rejection above 120 code points after trimming. | The issue explicitly requires HTTP 400 and unchanged persisted title. Truncation would silently alter user input. |
| Retain Java `String.trim()` and existing blank rejection. | The issue requires existing whitespace trimming and invalid-empty behavior. Broader whitespace normalization would change semantics beyond scope. |
| Count code points, not UTF-16 units or grapheme clusters. | Explicit issue requirement. Supplementary characters and combining marks need boundary coverage. |
| Validate before service invocation. | The issue explicitly requires invalid requests never to invoke rename. Persistence-only validation cannot satisfy this expectation. |
| Preserve field-based validation response structure. | Existing request validation uses the global validation handler; the issue requires unchanged response format. Exact new error wording is not specified. |

Human answers: none supplied. These are draft proposals grounded in the issue and inspected source, awaiting human review. Approval and merge of the planning PR authorize implementation; no approval is recorded here.

Unresolved product blockers: none identified. Implementation mechanism and test fixtures remain for engineering and QE planning.
