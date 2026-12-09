# Ullavox Backend

This directory contains the **Spring Boot** backend for Ullavox: a single Maven module (`chatapp`) under a parent POM that enforces code quality across it.

[← Back to Project Overview](../README.md)

---

## Features
- REST API for chat, tool calling, and conversation management
- Integration with Ollama for AI responses (model-agnostic — works with any model you've pulled)
- Registry-selected web-search tools, with configured legacy or Parallel provider behavior
- **Persistent chat context** — conversations are stored in SQLite (via Spring Data JPA) and survive restarts; an in-memory implementation also exists and is used in unit tests
- **Context window management** — long conversations are token-budgeted, with older turns folded into a running summary rather than sent to the model (or dropped) in full every turn
- Input validation and global exception handling
- SLF4J logging throughout the stack
- Configurable CORS and AI parameters
- **Quality gates use Checkstyle, Spotless and SpotBugs; PMD follows its configured non-failing reporting policy**

## Backend Structure
```
backend/
  README.md                # This file
  pom.xml                  # Parent POM (BOM import + code quality plugins)
  chatapp/                 # The Spring Boot application — main code, tests, and config
```

### Key packages (`chatapp/src/main/java/com/example/chatapp/`)
- `controller/` — REST endpoints (`ChatController`, `StreamController`, `ConversationController`) and request/response DTOs
- `service/` — `ChatService`, orchestrates engines and context
- `engine/` — `ChatEngine`/`OllamaChatEngine` (Ollama integration + tool loop), `ChatContextService` (context abstraction), `ContextWindowManager` (token-budget + summarization logic)
- `persistence/` — JPA entities (`Conversation`, `ChatMessageEntity`), repositories, `JpaChatContextService` (the default context implementation), `ConversationService` (backs the conversation-management API)
- `tool/` — registry-selected search/fetch tools and provider clients
- `context/` — shared context selection, prompt budgets and execution coordination
- `memory/` — explicit preferences, projects, notes and owner-scoped mutations
- `agent/` — durable Research lifecycle, bounded execution and evidence

## Setup & Development
1. **Install dependencies & build:**
   ```sh
   cd backend
   mvn clean verify
   ```
2. **Ensure Ollama is running:**
   - Install Ollama from [ollama.ai/download](https://ollama.ai/download)
   - Pull a model: `ollama pull granite4:3b`
   - Start the server: `ollama serve`
   - The default configuration expects Ollama at `http://localhost:11434`

3. **Run the backend app:**
   ```sh
   cd chatapp
   mvn spring-boot:run
   ```
4. **Configuration** — edit `chatapp/src/main/resources/application.properties`:
   ```properties
   # Ollama
   ollama.api.url=http://localhost:11434
   ollama.model=granite4:3b
   ollama.api.temperature=0.7

   # Context window management
   ollama.context.max-tokens=3000
   ollama.context.summary.enabled=true

   # Persistence (SQLite; the file's parent directory is created automatically)
   spring.datasource.url=jdbc:sqlite:./data/ullavox.db

   # CORS and other properties...
   ```
   Set `ULLAVOX_DB_PATH` to select an existing database file; the path above is
   relative to the process working directory. Before upgrading an existing
   installation, follow [the migration guide](../docs/rename-compatibility.md).

   Most of these are also overridable via environment variables — see the [root README](../README.md#manual-configuration).

## Current contracts

Use the [knowledge index](../docs/knowledge/index.md),
[conversation contracts](../docs/knowledge/contracts/conversations.md),
[context/data contracts](../docs/knowledge/contracts/context-and-data.md) and
[Research contracts](../docs/knowledge/contracts/research.md) for current behavior
and supporting source/tests. The tables below are navigation summaries.

## REST API
| Endpoint | Purpose |
|---|---|
| `GET /api/chat/servers` | List configured chat engines (e.g. `ollama`) |
| `GET /api/chat/models?server=` | List models available on a server |
| `POST /api/chat/send` | Send a message (non-streaming) |
| `POST /api/chat/stream` | Send a message, receive an SSE stream of tokens + tool events |
| `POST /api/chat/reset-context` | Clear a conversation's messages |
| `GET /api/chat/tools` | List registered tools |
| `GET /api/conversations` | List saved conversations, newest first |
| `GET /api/conversations/{id}/messages` | Get a conversation's messages (for resuming) |
| `PATCH /api/conversations/{id}` | Rename a conversation |
| `DELETE /api/conversations/{id}` | Delete a conversation |

## Agent API

`POST /api/agent-runs` accepts `goal`, `conversationId`, `server` (`ollama`), `model`, optional `attachments` (`[{"name":"notes.md","content":"..."}]`), and optional `chatRequest` using the validated chat request shape for prompt/settings/images. It returns HTTP 202 with a durable run. Only one agent task may be active per conversation (HTTP 409 for a duplicate).

Follow-ups inherit retained text files and web-access scope in the same conversation. Set `allowWebSearch` explicitly to change scope, or omit it to inherit; new text uploads default to Files only. New files replace retained files with the same name. Set `clearAttachments: true` to discard retained files for this and future turns (new attachments in that request are still accepted). Responses include `attachedFileNames` and `allowWebSearch` so clients can restore scope and show retained evidence.

Poll `GET /api/agent-runs/{id}`, restore tasks with `GET /api/agent-runs?conversationId=...`, or request cancellation with `POST /api/agent-runs/{id}/cancel`. Statuses are `QUEUED`, `RUNNING`, `CANCEL_REQUESTED`, `COMPLETED`, `FAILED`, or `CANCELLED`. `COMPLETED` indicates a returned response, not independent factual verification. The model/tool transcript is isolated from the conversation's system prompt; the submitted goal, final response, task snapshot, and evidence are persisted locally.

## Code Quality & Formatting

Chat requests can set `replaceGenerationConfig: true` to replace all saved generation overrides with the supplied `temperature`, `numCtx`, and `stopSequences`. Missing or blank values then use server defaults; sending the flag alone clears every override. Requests omitting the flag and all settings preserve the saved configuration.
All bound to the `verify` phase (so `mvn clean verify` runs everything below), or run individually:
- **Checkstyle** (Google Java Style): `mvn checkstyle:check`
- **PMD** (static analysis): `mvn pmd:check`
- **Spotless** (auto-formatting): `mvn spotless:apply`
- **SpotBugs** (bug detection): `mvn spotbugs:check`
- **JaCoCo** (coverage, ≥90% enforced): `mvn jacoco:report`

## Testing
```sh
cd backend/chatapp
mvn test              # unit + integration tests (JUnit 5, Mockito, Testcontainers)
```
Coverage report: `chatapp/target/site/jacoco/index.html` after running tests.

## Related
- **Frontend:** [../frontend/README.md](../frontend/README.md)
- **Project overview:** [../README.md](../README.md)

## Contributing
- Please open issues or pull requests for improvements or bug fixes.

## Prerequisites
- Java 25 (LTS)
- Maven 3.8+
- Docker (for Testcontainers)

> Uses Spring Boot 4.1.1 with Java 25; see the Maven POMs for the configured versions.
