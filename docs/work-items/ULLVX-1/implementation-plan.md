# ULLVX-1 implementation plan

Status: Draft, pending human review
source_sha: 0fb664dbd499608571d5a681ad9c26cdba33045a

## Current design

`ConversationController.rename` uses `@Valid` on `RenameRequest`, whose title has only `@NotBlank`. `ConversationService.renameInternal` trims before saving within existing ownership and transaction handling. `GlobalExceptionHandler` maps field validation errors to HTTP 400 JSON. Controller tests use standalone MockMvc and a mocked service; persistence tests use a local SQLite fixture. No implementation.diff was supplied.

## File/change map

Paths below are relative to `backend/chatapp/src/`.

| Path | Proposed change | AC |
| --- | --- | --- |
| `main/java/com/example/chatapp/controller/dto/RenameRequest.java` | Add field constraint; retain `@NotBlank`, getter and setter behavior. | AC-1–AC-5 |
| `main/java/com/example/chatapp/controller/dto/TrimmedTitleLength.java` (new) | Jakarta field constraint with message, groups and payload. | AC-2, AC-5 |
| `main/java/com/example/chatapp/controller/dto/TrimmedTitleLengthValidator.java` (new) | Validate trimmed code-point count, maximum 120. | AC-1, AC-2, AC-5 |
| `test/java/com/example/chatapp/ConversationControllerTest.java` | Configure validation and existing advice; add boundary and invalid-input coverage. | AC-1–AC-5 |
| `test/java/com/example/chatapp/persistence/ConversationServiceTest.java` | Verify saved normalized boundaries and unchanged persisted title after rejected PATCH. | AC-1, AC-2, AC-5 |

## Implementation sequence

1. Implement a stateless `ConstraintValidator<TrimmedTitleLength, String>`. Return true for null so `@NotBlank` owns empty-value rejection. Otherwise compute `trimmed.codePointCount(0, trimmed.length()) <= 120` after `String.trim()`. Use default message “must contain at most 120 Unicode code points after trimming”. Do not mutate request data.
2. Annotate the title field. Preserve controller delegation, service trimming, ownership locks, transaction boundaries and exception handler. Avoid `@Size`, which counts UTF-16 units.
3. Extend controller tests using a Jakarta-backed validator and `GlobalExceptionHandler`. Serialize shared title fixtures safely. Assert field-keyed errors and zero service interactions for every invalid request; retain valid missing-ID coverage.
4. Extend the persistence fixture with standalone MockMvc around the real service and advice. Seed an original title, reject an oversized PATCH, flush/clear and reload to verify no change. For accepted padded boundaries, assert response and reloaded title.

## Validation and compatibility

Separate CI should run focused controller/persistence tests and required Java 25 project checks, without live model/API calls. Cover short/120/121 titles, padded boundaries, missing/null/empty/blank values, supplementary characters and combining marks. Tests were not executed; no immutable CI evidence was supplied.

No dependency, resource, frontend, migration or build changes are required. Existing stored titles and other creation paths remain untouched. Risks: trim/strip substitution changes whitespace semantics; UTF-16 counting rejects valid supplementary titles. Roll back the constraint and added classes/tests; no data reversal is required.

Unanswered design questions: none. Human approval remains required.
