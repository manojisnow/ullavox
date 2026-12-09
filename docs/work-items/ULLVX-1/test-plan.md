# ULLVX-1 test plan

source_sha: 0fb664dbd499608571d5a681ad9c26cdba33045a

## Assessment and fixtures

The proposed constraint fits the requirements. `RenameRequest` currently has only `@NotBlank`; `ConversationController.rename` delegates raw input, and `ConversationService.renameInternal` trims on save. Existing controller tests lack explicit advice configuration; service tests assert returned titles without reloading persistence. No implementation diff was supplied.

Paths below are relative to `backend/chatapp/src/`. Extend `test/java/com/example/chatapp/ConversationControllerTest.java` with a Jakarta validator and `GlobalExceptionHandler`. Use JSON serialization, a mocked service, existing ID `c1`, missing ID `nope`, and original title `Original`. Define A(n) as n ASCII `a` characters, S(n) as n supplementary U+1F600 characters, and C(n) as n repetitions of `e` plus U+0301 (2n code points). Padding is space, tab and CR/LF. Use the existing SQLite fixture in `test/java/com/example/chatapp/persistence/ConversationServiceTest.java` for real-service MockMvc cases; seed, flush and clear before requests, then flush, clear and reload afterward.

## Cases

**TC-01: Accepted boundaries**

Covers: AC-1

Level: JUnit/Mockito MockMvc. Submit PATCH `/api/conversations/c1` with `x`, `New Name`, A(120), padded `x`, and padded A(120). Stub corresponding trimmed summaries. Expect 200, existing summary fields and trimmed title; verify one rename invocation with the original request value. This checks acceptance and delegation; TC-06 proves actual trimming.

**TC-02: Oversized input**

Covers: AC-2

Level: JUnit/Mockito MockMvc. Submit A(121) and padded A(121). Expect 400, JSON object containing a nonempty string under `title`, and zero service interactions. Do not lock unspecified message wording.

**TC-03: Invalid empty values**

Covers: AC-3

Level: JUnit/Mockito MockMvc. Submit `{}`, explicit null, empty string, spaces, and escaped tab/CR/LF only. Expect 400 with the field-based error shape and zero service interactions for every input.

**TC-04: Missing conversation**

Covers: AC-4

Level: JUnit/Mockito MockMvc. Return empty from rename for `nope`; PATCH valid `x` and A(120). Expect 404 with the existing empty body and one rename call each. Repeat with A(121): expect 400 and no service interaction, preserving validation before lookup.

**TC-05: Unicode and trim semantics**

Covers: AC-1, AC-2, AC-5

Level: JUnit/Mockito MockMvc. Submit S(120), padded S(120), and C(60): expect 200. Submit S(121) and C(60) + `a`: expect 400 and zero service interactions. Submit U+2003 + A(118) + U+2003: accept unchanged; with A(119), reject. These nonblank inputs distinguish `trim()` from `strip()` without depending on Unicode-only blank classification.

**TC-06: Persistence and response**

Covers: AC-1, AC-2, AC-3, AC-5

Level: JUnit integration, real service/controller and isolated SQLite. PATCH padded A(120) and S(120); assert trimmed response and reloaded title. Independently reseed Original for A(121), S(121), null and blank requests; assert 400 and reloaded Original. Never use a direct service rejection test: validation belongs at the HTTP boundary.

## Evidence and review gate

Tests were not executed; no immutable CI evidence was supplied. On the code PR, require baseline and proposed Maven/JUnit reports from the separate secret-free CI job, using the approved planning merge as baseline, not this analysis SHA. Record both revisions, identical commands/JDK, test counts, failures/skips and baseline failure comparison. Require focused cases and configured backend checks without live Ollama/API calls; CI must provision isolated disposable persistence storage.

Retain existing list/messages/delete and missing-rename regressions. Human QE must review coverage, CI differences and machine-readable validation errors before signoff. Accessibility review covers readable field errors; no frontend change requires assistive-technology execution. No behavioral ambiguity blocks planning; approval remains pending.
