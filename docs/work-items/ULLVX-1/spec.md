# ULLVX-1: Limit conversation rename titles to 120 characters

Status: Draft
Approval: Pending human review
source_sha: 0fb664dbd499608571d5a681ad9c26cdba33045a

## Problem and current behavior

Oversized conversation titles can be saved through PATCH `/api/conversations/{id}`.

Source paths below are relative to `backend/chatapp/src/`:

- `main/java/com/example/chatapp/controller/dto/RenameRequest.java` applies `@NotBlank`, with no length constraint.
- `main/java/com/example/chatapp/controller/ConversationController.java:43` validates the request, delegates rename, and returns a conversation summary or HTTP 404.
- `main/java/com/example/chatapp/persistence/ConversationService.java:86` saves `title.trim()`.
- `main/java/com/example/chatapp/controller/GlobalExceptionHandler.java:15` returns validation errors as a field-to-message JSON map.
- `test/java/com/example/chatapp/ConversationControllerTest.java:65` covers successful rename and nonexistent conversation; `test/java/com/example/chatapp/persistence/ConversationServiceTest.java:96` covers trimming on save.

## Proposed behavior

Reject invalid titles before invoking the rename service. Preserve existing blank validation. For length validation, apply the existing Java `String.trim()` semantics and count Unicode code points in the result. Accept 1–120 code points inclusive; reject longer titles without truncation. Save accepted titles with surrounding whitespace removed. Preserve existing response formats, including field-based validation errors and successful conversation summaries.

## Scope and exclusions

Java backend rename validation and automated tests only. No frontend, dependency, database migration, workflow, or build changes. No change to other title creation paths, ownership rules, or conversation lookup behavior.

## Assumptions, risks, and accessibility

“Trimming” means the current `String.trim()` behavior, not broader Unicode whitespace normalization. Retain existing `@NotBlank` behavior. Code points differ from UTF-16 units and visible grapheme clusters: supplementary characters count once; combining marks count separately. Tests must catch incorrect counting and validation before trimming. Backend errors must remain machine-readable; frontend presentation and assistive-technology behavior are outside scope.

## Acceptance criteria

### AC-1: Accept valid normalized titles

Given an existing accessible conversation and a nonblank title with 1–120 code points after trimming, when PATCH is submitted, then return HTTP 200 and save and return the trimmed title. Cover a short title, exactly 120 code points, and surrounding whitespace, including padding around a 120-code-point title.

### AC-2: Reject oversized titles

Given a title exceeding 120 code points after trimming, when PATCH is submitted, then return HTTP 400 using the existing validation response format, never invoke the rename service, and leave the existing title unchanged. Cover 121 code points.

### AC-3: Preserve invalid-empty handling

Given a missing, null, empty, or whitespace-only title, when PATCH is submitted, then return HTTP 400 and never invoke the rename service.

### AC-4: Preserve missing-conversation behavior

Given a valid title and a nonexistent conversation, when PATCH is submitted, then return HTTP 404.

### AC-5: Count Unicode code points

Given titles containing supplementary Unicode characters, when PATCH is submitted, then accept exactly 120 code points and reject 121, regardless of UTF-16 length. Cover combining marks as separate code points.

## Verification and open questions

Automated tests must require no live Ollama or external APIs. Tests were not run; no CI evidence was supplied. No unresolved product questions identified. Human review remains pending.
