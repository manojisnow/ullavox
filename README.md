# Ullavox - AI Chat Application

[![CI](https://github.com/manojisnow/ullavox/actions/workflows/ci.yml/badge.svg)](https://github.com/manojisnow/ullavox/actions/workflows/ci.yml)
[![Release](https://github.com/manojisnow/ullavox/actions/workflows/release.yml/badge.svg)](https://github.com/manojisnow/ullavox/releases/latest)
[Docker Hub: dumanoj/ullavox](https://hub.docker.com/r/dumanoj/ullavox)

A modern chat application built with React and Spring Boot that uses Ollama for local AI models.

![Ullavox interface with project navigation, model selection, and a spacious composer](docs/images/ullavox-interface.jpg)

Ullavox v1.7.0 is available on [GitHub Releases](https://github.com/manojisnow/ullavox/releases/tag/v1.7.0)
and [Docker Hub](https://hub.docker.com/r/dumanoj/ullavox).
Existing users must follow [upgrade instructions](docs/rename-compatibility.md)
to retain their data with the new configuration and storage names.

## ⚡ Zero-Setup Quick Start

Just Docker required — no repo clone, no build, no manual model setup.

```bash
# 1. Download the compose file
curl -fsSL https://github.com/manojisnow/ullavox/releases/latest/download/docker-compose.release.yml \
  -o docker-compose.ullavox.yml

# 2. Run it
docker compose -f docker-compose.ullavox.yml up
```

Open **http://localhost:8080** — done.

> The default AI model (`granite4:3b`, ~2.1 GB) is pulled automatically on first run and cached in
> a Docker volume. Subsequent starts are instant. To use a different model, create a `.env` file
> next to the compose file with `OLLAMA_MODEL=<model-name>`.

---

## Product and engineering knowledge

Start at the [knowledge index](docs/knowledge/index.md) for product intent, current
contracts, architecture, decisions, glossary and verification. Earlier designs
and dated evidence are kept in [history](docs/history/index.md).

## Prerequisites

For zero-setup quick start:
- Docker and Docker Compose (that's all!)

For local development:
- Java 25 LTS
- Node.js 24.15+ (Node 24 LTS; `frontend/.nvmrc`)
- Maven
- [Ollama](https://ollama.ai/) with your preferred model (default: granite4:3b)

## Development Options

### Option 1: Docker Compose from Source (Contributors / Developers)

Builds the image locally from source. Use this if you are making code changes and want to test
the full stack end-to-end. Requires cloning the repository.

1.  **Ensure Docker Desktop is running.**

2.  **From the project root, run:**

```bash
# Build and start everything
docker compose up --build -d

# View logs
docker compose logs -f
```

After the containers are up and running, you'll need to download the granite4:3b model:

```bash
# Download the granite4:3b model
docker compose exec ollama ollama pull granite4:3b
```

The Ollama model will be cached in a Docker volume and won't need to be downloaded again.

The frontend is compiled and served directly by the Spring Boot backend — there is only one server.
Open your browser and go to: http://localhost:8080

#### Bonus:
If you have enough resources and want to download a different model, you can do so by running the following command:

```bash
docker compose exec ollama ollama pull <model_name>
```

### Option 2: Local Development

1. Start Ollama server and pull the model:
```bash
ollama serve
ollama pull granite4:3b
```

You can download a different model by replacing `granite4:3b` with your desired model name. Be considerate of your system resources, as some models can be quite large.

2. Start the backend:
```bash
cd backend/chatapp
mvn spring-boot:run
```

3. Start the frontend:
```bash
cd frontend
npm ci
npm start
```

### Option 3: Docker + Local Ollama

If you prefer to run Ollama locally (useful if you use Ollama for other projects) but want to containerize the Ullavox application:

1. Start Ollama locally and pull the model:
```bash
ollama serve
ollama pull granite4:3b
```

2. Build the source image, then run it with host access to Ollama:
```bash
docker build -t ullavox .
```
```bash
docker run -d --name ullavox_app \
  -p 127.0.0.1:8080:8080 \
  -v ullavox_data:/app/data \
  -e OLLAMA_API_URL=http://host.docker.internal:11434 \
  -e OLLAMA_MODEL=granite4:3b \
  ullavox
```

> The image serves both the frontend and backend from a single origin on `:8080` — no separate
> `:3000` port. `-v ullavox_data:/app/data` persists conversation history (SQLite) across restarts.

This setup is particularly useful if you:
- Already have Ollama running locally
- Use Ollama with other applications
- Want to manage Ollama models separately
- Need to switch between different Ollama versions

### Option 4: Hybrid Setup (Local App + Docker Ollama)

If you want to run the application locally but use Ollama in Docker:

```bash
# Start only Ollama
docker compose up -d ollama

# Then run backend and frontend locally as in Option 2
```

## Configuration

### Docker Compose Environment Variables

Create a `.env` file to customize the setup:

```env
OLLAMA_MODEL=codellama      # Use a different model
OLLAMA_API_TEMPERATURE=0.5  # Adjust temperature
```

### Manual Configuration

For a locally built image with Ollama running on the host, you can configure:

```bash
docker run -d --name ullavox_app \
  -p 127.0.0.1:8080:8080 \
  -v ullavox_data:/app/data \
  -e OLLAMA_API_URL=http://host.docker.internal:11434 \
  -e OLLAMA_MODEL=granite4:3b \
  -e OLLAMA_API_TEMPERATURE=0.7 \
  ullavox
```

Available variables:
- `ULLAVOX_BIND_ADDRESS`: Compose host bind address (default: `127.0.0.1`).
- Compose users can pass a custom database path through a service environment override; see [upgrade instructions](docs/rename-compatibility.md).
- `OLLAMA_API_URL`: Ollama server URL
- `OLLAMA_MODEL`: AI model to use (default: granite4:3b)
- `OLLAMA_API_TEMPERATURE`: Model temperature (default: 0.7) — server-wide default; any conversation can override it via the generation settings panel (see [Features](#chat))
- `PORT`: Backend port (default: 8080)
- `CORS_ALLOWED_ORIGINS`: CORS origins (default: http://localhost:3000)
- `ULLAVOX_DB_PATH`: SQLite database file path (default: `/app/data/ullavox.db` in Docker, `./data/ullavox.db` locally) — conversation history is stored here
- `OLLAMA_CONTEXT_MAX_TOKENS`: token budget for what's sent to the model each turn (default: 3000); older messages are folded into a running summary rather than dropped
- `OLLAMA_CONTEXT_SUMMARY_ENABLED`: whether to summarize messages that fall out of the context window (default: true)
- `OLLAMA_CONTEXT_NUM_CTX`: if set (>0), passed to Ollama as `options.num_ctx` to size the model's own context window — server-wide default; overridable per-conversation the same way

## Project Structure

```
ullavox/
├── backend/           # Spring Boot backend
│   └── chatapp/          # Main application module
├── frontend/         # React frontend
├── scripts/          # Utility scripts
└── docker-compose.yml # Complete development environment
```

## Features

### Preferences and projects
- **Optional onboarding** — save response preferences, background and goals locally; skip setup or edit them later in Preferences.
- **Project context** — organize chats into projects with project instructions and explicitly saved notes, decisions and constraints.
- **Controlled recall** — enable preferences and project context per chat. Selected, pinned and matching project notes are bounded, and Context used reports what was supplied.
- **Independent saved notes** — deleting a source chat removes its source link while preserving the saved project note. Remove notes explicitly or delete their owning project.
- **Local ownership** — one internal local identity owns the database records; accounts and cloud synchronization are not required. Included context is still sent to whichever model you select.

See [preferences, project memory and upgrade behavior](docs/local-memory.md) for context selection, data handling and backup/rollback instructions.

### Chat
- **Real-time streaming** — responses appear token by token via SSE (Server-Sent Events), with a toggle to switch to non-streaming mode
- **Markdown rendering** — bot replies render as rich markdown with syntax-highlighted code blocks (via `react-markdown` + `react-syntax-highlighter`)
- **Conversation instructions** — open Context → Advanced to set custom instructions for the current conversation; saved with that conversation
- **Context reset** — clear the current conversation's messages without restarting the server
- **Multi-model support** — switch between any models pulled into Ollama at any point; switching mid-conversation continues the same conversation rather than starting a new one
- **Context window management** — long conversations stay fast and coherent: once a conversation exceeds a token budget, older turns are automatically folded into a running summary instead of being sent to the model in full every turn. The full conversation is always still stored and shown — only what's *sent to the model* is trimmed. Configurable via `OLLAMA_CONTEXT_*` (see [Manual Configuration](#manual-configuration))
- **Image input** — attach up to 4 images to a message for vision-capable models (e.g. `gemma3`/`gemma4`); the attach button only appears when the selected model reports `vision` support. Images persist with the conversation and are shown again on resume
- **Per-conversation generation settings** — Context → Advanced lets you override temperature, context size (`num_ctx`), and stop sequences for that conversation only; each field falls back to the server default when left blank. Settings are saved with the conversation and restored on resume, isolated from every other conversation. To reset saved overrides, clear the fields and send your next message.

### Agent mode
- Ask naturally; no tool names are needed. The model chooses tools within the permitted scope. The visible **Include web sources** control selects Web or Files + Web. Attaching text files defaults to **Files only**, enforced by the backend; enable web sources for mixed research. API callers can set `allowWebSearch`; when omitted it defaults to false with text attachments and true otherwise.
- Switch from **Chat** to **Research** for a bounded research or file-analysis task. The agent can use the configured web-search provider and, with Parallel enabled, read public source pages and then reviews its draft against the available evidence before returning a response.
- Run `python3 scripts/verify-agent-followups.py` against the local app with `qwen2.5:14b` installed for the five-turn regression: total, explanation, hypothetical adjustment, original-file lookup, and explicit clearing.
- **Follow-ups** reuse retained text files, the saved web-access scope, and up to 8,000 characters of prior retrieved source excerpts within the same conversation. New uploads replace retained files with the same name. **Clear retained files** removes them from the next task; a new conversation starts without prior evidence. History and evidence remain bounded; this is not unlimited conversation memory.
- **Files** accepts up to 4 text, Markdown, CSV, JSON, or code files, with a combined limit of 24,000 characters. File attachments are stored in the local conversation database; selecting a cloud Ollama model sends task input to that model's provider. PDF, Office documents, editing files, and executing code are not supported in this version.
- Progress shows actual searches, expandable evidence, and the draft-review step. Reloading or changing conversations restores the latest task. A temporary connection failure retries status checks without starting another task.
- **Cancel** stops at the next checkpoint after an in-flight request returns. Model calls have a 3-minute read timeout; search-provider calls have a 30-second read timeout. Tasks interrupted by a server restart are marked failed with a retry message.
- **Response ready** means an answer was returned, not that its factual claims were independently proven. The review uses the same model. URLs absent from retrieved or attached evidence trigger one correction attempt. If that attempt is empty or still includes unsupported URLs, the agent returns a limitation message instead of the rejected answer. You should still inspect the sources for important claims. Source excerpts can be incomplete; the agent cannot browse arbitrary pages. If an answer omits links, Ullavox shows up to five available web-source links from its evidence.

### Conversation History
- **Persistent, resumable conversations** — every conversation is saved to a local SQLite database and survives app restarts and container recreation
- **Sidebar** — lists all conversations (newest first); click to resume, rename inline, or delete
- **Auto-titled** — each conversation is titled from your first message

### Tool Calling
- **Web search** — uses Brave Search when `BRAVE_SEARCH_API_KEY` is configured. Without a search API key, it uses DuckDuckGo reference summaries, Wikipedia, and Google News; these fallbacks cannot reliably answer every current-information request. Results are filtered for topic relevance and `site:` restrictions. Source URLs are included when returned by the provider.
- **Live tool call cards** — while the model is searching, a pulsing card appears in the chat; it expands with the result once done
- **Extensible framework** — add new tools by implementing the `Tool` interface and registering as a Spring `@Component`; no other wiring needed

To enable web search, set in `backend/chatapp/src/main/resources/application.properties`:
```properties
tools.websearch.enabled=true
```

For full web search, set `BRAVE_SEARCH_API_KEY` in the backend environment (or the Compose `.env` file). See the [Brave Search API documentation](https://api-dashboard.search.brave.com/app/documentation/web-search). Existing Google Custom Search customers can instead set `GOOGLE_API_KEY` and `GOOGLE_SEARCH_ENGINE_ID`; [Google is retiring that API in January 2027](https://developers.google.com/custom-search/v1/overview). Search results are excerpts, not full pages. Provider failures fall through to the next provider. After five total search/page-read calls the agent finishes with available evidence and explains anything it could not verify, rather than asking the user to narrow a reasonable task.

To use Parallel search and public-page excerpts, set `WEB_SEARCH_PROVIDER=parallel` in the backend environment or Compose `.env`. No key is required for light personal use; `PARALLEL_API_KEY` is optional for authenticated access and may incur provider charges. The default `legacy` provider preserves the existing search options. Parallel failures are reported explicitly rather than silently switching providers. Files-only agent tasks cannot invoke either web tool. Each conversation has a persisted random provider session ID; client conversation names are not sent as identifiers. See [Parallel setup and terms](docs/parallel-search.md) before enabling it.

### UI / UX
- **Dark mode** — automatic via `prefers-color-scheme`, no toggle needed
- **Quiet conversation layout** — restrained surfaces, a readable transcript, and a spacious composer with separate writing and control rows
- **Context drawer** — project assignment, preferences, saved notes, and advanced settings stay accessible without crowding the conversation; changes save explicitly or before sending
- **Project navigation** — open an existing project conversation or start a new chat with inherited project context; compact screens use a navigation drawer
- **Shared design tokens** — consistent spacing, colours, radii, and transitions throughout
- **Auto-resize textarea** — input grows as you type, capped at 120px
- **Enter to send, Shift+Enter for newline**
- **Typing indicator** — animated dots while waiting for the first token
- **Toast notifications** — errors auto-dismiss after 5 seconds
- **Accessible** — `aria-label` on all interactive elements

## Development Notes

- Keep credentials in ignored local environment files or GitHub Secrets. `.env` and `.env.*` are ignored; only safe `.env.example`, `.env.sample`, and `.env.template` files are allowed as templates. The [Secret scanning workflow](docs/secret-scanning.md) runs Gitleaks against full Git history on pull requests and pushes to `main`, with secret values redacted from logs.
- Frontend runs in development mode with hot-reload (Vite)
- Backend uses Spring Boot with embedded Tomcat and a bounded SSE thread pool (`AsyncConfig`)
- Conversation history is persisted to a local SQLite database (via Spring Data JPA), not kept in memory — it survives restarts
- Docker Compose provides complete environment; Ollama models and conversation history are each cached in their own Docker volume
- The production container runs as a dedicated non-root user
- Quality gates: JaCoCo ≥ 90% coverage · SpotBugs · Checkstyle (Google Java Style) · PMD · Spotless

## Contributing

1. Fork the repository
2. Create your feature branch (`git checkout -b feature/amazing-feature`)
3. Commit your changes (`git commit -m 'Add some amazing feature'`)
4. Push to the branch (`git push origin feature/amazing-feature`)
5. Open a Pull Request

## License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

Framework versions, migration details, and rollback guidance: [framework upgrade](docs/framework-upgrade.md).

## Previous release: v1.6.0

Version 1.6.0 added a quieter conversation UI, local preferences, projects and explicitly saved project notes. See the [release notes](docs/releases/v1.6.0.md) for capabilities, external-data handling, installation, and backup/rollback instructions.

Technical release procedure: [releasing Ullavox](docs/releasing.md).
