# Claude Computer Use — Multi-Session Agent Backend

**Author: Shizhe Zhang**

A production-ready, async multi-session backend for Anthropic's Claude Computer Use API. Each user task runs in an isolated Docker container with its own virtual desktop (Xvfb + Firefox + noVNC), orchestrated by a FastAPI backend with real-time WebSocket streaming.

---

## Demo

> 🎬 **Demo video coming soon** — will include audio walkthrough of launching concurrent sessions, live VNC view, and chat streaming.

`[PLACEHOLDER: demo.mp4]`

---

## Architecture Overview

```
Browser (3-panel UI)
  ├── REST API  →  FastAPI (project_root/)
  ├── WebSocket →  real-time thoughts / screenshots / tool calls
  └── VNC iframe → noVNC inside worker container

FastAPI Backend
  ├── POST /sessions   → asyncio.create_task → agent loop
  ├── docker_service   → spawns sibling worker containers
  ├── agent_service    → Anthropic API + ComputerTool
  └── SQLite (async)   → sessions + full message history
```

---

## Dev Setup

### Prerequisites

- Docker + Docker Compose
- Python 3.12+ (for local dev only)
- Anthropic API key

### 1. Clone & configure

```bash
git clone <repo-url>
cd Backend_Claude_Dev
cp .env.example .env
# Edit .env and set your ANTHROPIC_API_KEY
```

### 2. Build and run

```bash
# Build both the worker image and backend, then start
docker build -t computer-use-demo:latest .          # worker image (Xvfb + Firefox + noVNC)
docker compose up --build                           # backend (FastAPI)
```

### 3. Open the UI

```
http://localhost:8000
```

Click **"New Agent Task"**, type a prompt (e.g. `Search the weather in Dubai`), and watch the agent run in real time.

### Environment variables

| Variable | Description |
|---|---|
| `ANTHROPIC_API_KEY` | Your Anthropic API key (required) |

---

## API Documentation

Interactive Swagger docs available at `http://localhost:8000/docs` when the server is running.

### Sessions

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/api/v1/sessions` | List all sessions (newest first) |
| `POST` | `/api/v1/sessions` | Create and start a new agent session |
| `GET` | `/api/v1/sessions/{id}` | Get session status and metadata |
| `GET` | `/api/v1/sessions/{id}/messages` | Get full chat history for a session |

**POST `/api/v1/sessions`**
```json
// Request
{ "prompt": "Search the weather in Dubai" }

// Response
{
  "id": "uuid",
  "prompt": "Search the weather in Dubai",
  "status": "pending",
  "vnc_port": null,
  "created_at": "2026-03-16T10:00:00Z"
}
```

### WebSocket

```
WS /api/v1/ws/{session_id}
```

**Incoming message types:**

| `type` | Payload | Description |
|--------|---------|-------------|
| `message` | `{role, content}` | Persisted chat message (user/assistant/tool) |
| `screenshot` | `{data: base64}` | Latest screenshot from the VM |
| `vnc_ready` | `{vnc_port}` | VNC is ready to connect |
| `status` | `{content}` | `running` / `completed` / `failed` |
| `error` | `{content}` | Agent error message |

---

## Sequence Diagram

```
Client          FastAPI         AgentService      Docker          Anthropic API
  │                │                 │               │                  │
  │─POST /sessions─▶                 │               │                  │
  │                │─create_task────▶│               │                  │
  │◀───session_id──│                 │               │                  │
  │                │                 │─spawn_worker─▶│                  │
  │─WS connect────▶│                 │               │                  │
  │                │                 │◀──container_id─│                  │
  │◀──vnc_ready────│◀────broadcast───│               │                  │
  │                │                 │                                   │
  │                │                 │────── messages.create ───────────▶│
  │                │                 │◀───── assistant response ─────────│
  │◀──thought──────│◀────broadcast───│                                   │
  │                │                 │─── exec xdotool in container ────▶│
  │◀──screenshot───│◀────broadcast───│                                   │
  │                │                 │  (loop max 15 turns)              │
  │◀──status:done──│◀────broadcast───│                                   │
```

---

## Project Structure

```
project_root/       FastAPI backend
  api/              REST + WebSocket routes
  services/         agent loop, Docker orchestration
  agents/           ComputerTool (xdotool actions)
  core/             config, WebSocket manager
  db/               SQLAlchemy models + async engine
  schemas/          Pydantic request/response models

image/              Worker container scripts
  entrypoint.sh     starts Xvfb → noVNC → Firefox
  *.sh              individual service startup scripts

index.html          3-panel frontend (sidebar / VNC / chat)
Dockerfile          worker image
Dockerfile.backend  backend image
docker-compose.yml  service wiring
```

---

## Concurrency Model

Each session runs as an independent `asyncio.create_task` coroutine. While one session awaits an Anthropic API response or Docker exec, other sessions continue running — no threads, no blocking. Each session has:

- Its own Docker container (isolated display, filesystem, network)
- Its own WebSocket channel (messages scoped by `session_id`)
- Its own DB rows (sessions + messages tables)
