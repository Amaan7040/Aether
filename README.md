# Aether — Multi-User AI Chat Workspace Built with FastAPI & Google ADK

Aether is a full-stack conversational AI web application built with **FastAPI** and the **Google Agent Development Kit (ADK)**. It provides a multi-user chat experience with account authentication, persistent session management (pin, rename, delete), dynamic Gemini model selection, multimodal file/image uploads, and interactive rich-content rendering.

## Overview & Purpose

Most local ADK scripts or quick demos run as a single-user loop or use in-memory sessions that reset when a process stops. **Aether** wraps Google ADK's `Runner`, `DatabaseSessionService`, and `Event` model inside a FastAPI web application with a single-page HTML/CSS/JavaScript interface so multiple users can sign up, log in, organize isolated chat histories, and share direct session URLs (`/c/<session_id>`).

## Key Features

* **Multi-User Authentication & Isolation:** Sign up and login backed by SQLite (`users.db`), SHA-256 password hashing, and `HttpOnly` cookie tokens (`7-day` `max_age`) so each user only accesses their own sessions.

* **Persistent ADK Session Memory:** Uses ADK's `DatabaseSessionService` (`sessions.db` with `aiosqlite`) and `runner.run_async()` so conversation history and events persist across page reloads and server restarts.

* **Collapsible Slide-In / Slide-Out Sidebar & Session Controls:** Collapse or expand the chat sidebar smoothly on both desktop and mobile, and use the three-vertical-dots (`⋮`) menu on any chat item to **Pin/Unpin**, **Rename**, or **Delete** sessions permanently.

* **URL-Synced Sessions:** Opening or starting a conversation updates the browser URL to `/c/<session_id>` via the History API, supporting reloads and browser back/forward navigation.

* **Dynamic Model Selection:** Switch between `gemini-3.6-flash`, `gemini-3.5-flash`, `gemini-2.5-pro`, and `gemini-2.5-flash` from the chat composer.

* **Image & File Attachments:** Upload images, PDFs, or text/code/data files alongside prompts using `types.Part.from_bytes`.

* **Rich Output & Artifact Preview:** Renders Markdown, syntax-highlighted code blocks, data tables (with CSV export), Chart.js charts, Mermaid diagrams, and a side-by-side preview drawer for generated HTML UI snippets.

* **Responsive Single-File UI:** Built in a single self-contained `templates/index.html` file with an interactive landing page preview, password visibility toggle, typewriter response animation, and mobile-friendly drawer navigation.

## How It Works (End-to-End Flow)

### 1. New User & Authentication Flow

1. Visiting `/` serves `templates/index.html`, which checks `/api/me`. Unauthenticated visitors see the Aether landing page and can open the Sign Up or Login view.

2. Submitting `/api/signup` validates input with Pydantic, hashes the password with SHA-256, stores the user in `users.db`, generates a random token (`secrets.token_urlsafe(32)`), and sets an `HttpOnly` `auth_token` cookie.

3. Returning users either resume via a valid `auth_token` cookie or log in through `/api/login` to receive a fresh cookie.

### 2. Chat & Session Management Flow

1. Once authenticated, the frontend loads the user's existing sessions via `/api/sessions` (`DatabaseSessionService.list_sessions` merged with pin/title metadata from `users.db`).

2. Clicking the three-vertical-dots menu (`⋮`) on any session allows pinning (`PATCH /api/sessions/<session_id>`), renaming (`PATCH /api/sessions/<session_id>`), or deleting (`DELETE /api/sessions/<session_id>`).

3. Selecting a chat updates the URL to `/c/<session_id>` and fetches prior messages from `session.events` via `/api/sessions/<session_id>/messages`.

4. Sending a prompt or attachment posts `FormData` (`text`, `model`, optional `session_id`, and optional `file`) to `/api/chat`, which creates a new ADK session if needed, runs `runner.run_async()`, and returns the final response text and `session_id`.

## Tech Stack

| Layer | Technologies | Role | 
| ----- | ----- | ----- | 
| **Backend & API** | FastAPI, Uvicorn, Pydantic, `python-multipart` | Serves the web UI, handles auth cookies, session CRUD, and file uploads | 
| **AI & Sessions** | Google ADK (`Runner`, `Agent`, `DatabaseSessionService`), `google-genai` | Executes agents asynchronously and persists sessions/events | 
| **Databases** | SQLite3, `aiosqlite`, SQLAlchemy | Stores user accounts, tokens & session metadata (`users.db`) and ADK session state (`sessions.db`) | 
| **Frontend** | HTML5, CSS3, Vanilla JS, Marked.js, Highlight.js, Chart.js, Mermaid.js | Implements landing/auth/chat UI, collapsible sidebar, URL routing, and rich renderers | 

## Project Structure

```text
Ather/
├── internal_chatbot/
│   ├── __init__.py
│   ├── .env                 # Add GOOGLE_API_KEY here
│   └── agent.py             # ADK Agent builder (get_agent) & system instructions
├── templates/
│   └── index.html           # Landing page, Auth screen, Chat UI & Preview drawer
├── .gitignore               # Ignores venv/, *.db, .env, and __pycache__/
├── app.py                   # FastAPI app, SQLite auth, session CRUD & /c/{session_id} route
├── chat_service.py          # Async ADK Runner, DatabaseSessionService & history helpers
├── requirements.txt         # Python package dependencies
├── sessions.db              # Auto-generated SQLite DB for ADK chat sessions
└── users.db                 # Auto-generated SQLite DB for user accounts, tokens & session metadata
```

## Notes for GitHub & Production

* **Ignore local secrets and databases:** Ensure `.gitignore` excludes `venv/`, `internal_chatbot/.env`, `sessions.db`, `users.db`, and `__pycache__/` before pushing to GitHub.

* **Prototype auth scope:** The current authentication setup uses SHA-256 password hashing and SQLite token rows suitable for local demos and learning—consider upgrading to a dedicated password hashing library (such as `bcrypt` or `argon2`), HTTPS cookies, and production session/rate-limit controls before public deployment.

## Setup & Run Commands

1. **Clone the repository and open the project directory:**

   ```bash
   git clone https://github.com/Amaan7040/Aether.git
   cd Ather
   ```

2. **Create and activate a virtual environment (`venv`):**

   ```bash
   # Windows (PowerShell)
   python -m venv venv
   .\venv\Scripts\Activate.ps1

   # Windows (Command Prompt)
   python -m venv venv
   venv\Scripts\activate.bat

   # macOS / Linux
   python3 -m venv venv
   source venv/bin/activate
   ```

3. **Install dependencies inside the active `venv`:**

   ```bash
   pip install -r requirements.txt
   ```

4. **Set your Gemini API key in `internal_chatbot/.env`:**

   ```env
   GOOGLE_API_KEY=your_api_key_here
   ```

5. **Start the application server (with `venv` active):**

   ```bash
   uvicorn app:app --reload
   ```

6. **Access the workspace:** Open `http://127.0.0.1:8000` in your browser, sign up, and start chatting.