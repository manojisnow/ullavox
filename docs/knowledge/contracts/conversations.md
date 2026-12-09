# Chat and conversation contracts

Status: Current
Reviewed: 2026-12-09
Reviewed-source: `3b19d8355ebd771aca4539848f631a007a476057`

## Current contracts

- **CHAT-1:** model changes retain the conversation identity and saved transcript.
  Model input is bounded; older context can be summarized without deleting the
  stored history. Generation settings belong to a conversation.
- **CHAT-2:** ordinary sends require nonblank message/server/model/session fields
  and a stream flag. Streaming returns SSE; inspect StreamController and client
  parsing before changing event payloads.
- **CHAT-3:** omitted generation overrides preserve saved configuration.
  Explicit replacement uses supplied overrides and clears omitted ones back to
  defaults. Do not treat omission and explicit clearing as equivalent.
- **CONV-1:** list returns conversation summaries; messages expose renderable user
  and assistant content, omitting intermediate tool rows and empty assistant text.
- **CONV-2:** rename accepts a nonblank title, trims it before persistence, and
  returns 200 with a summary or 404 for a nonexistent conversation. The current
  request DTO defines no maximum title length. A requested new limit is a proposed
  contract change until implemented and reviewed.
- **CONV-3:** deleting an inactive conversation returns 204. Active application
  Agent work prevents deletion with 409. Independent saved notes survive, with
  source links removed; see [context/data contracts](context-and-data.md).

## API map

| Route | Purpose |
| --- | --- |
| GET /api/chat/servers, /api/chat/models, /api/chat/tools | Discover engines, models and tools |
| POST /api/chat/send, /api/chat/stream | Ordinary or streamed chat |
| POST /api/chat/reset-context | Reset conversation context/history |
| GET /api/chat/conversations/{id}/execution | Read execution state |
| GET /api/conversations | List summaries |
| GET /api/conversations/{id}/messages | Resume renderable history |
| PATCH /api/conversations/{id} | Rename using a title field |
| DELETE /api/conversations/{id} | Delete an inactive conversation |

Bean-validation failures return a field-to-message map with HTTP 400.
Response-status and illegal-argument handlers use an error field; error shapes
are not all interchangeable. Preserve existing status/payload contracts unless
an approved change explicitly replaces them.

## Evidence

[ChatController](../../../backend/chatapp/src/main/java/com/example/chatapp/controller/ChatController.java),
[StreamController](../../../backend/chatapp/src/main/java/com/example/chatapp/controller/StreamController.java),
[RenameRequest](../../../backend/chatapp/src/main/java/com/example/chatapp/controller/dto/RenameRequest.java),
[ConversationService](../../../backend/chatapp/src/main/java/com/example/chatapp/persistence/ConversationService.java),
[exception handlers](../../../backend/chatapp/src/main/java/com/example/chatapp/controller/GlobalExceptionHandler.java),
[controller tests](../../../backend/chatapp/src/test/java/com/example/chatapp/ConversationControllerTest.java),
[service tests](../../../backend/chatapp/src/test/java/com/example/chatapp/persistence/ConversationServiceTest.java).
