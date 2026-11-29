import os
import sqlite3
import time
from pathlib import Path
from typing import AsyncGenerator, Optional

from dotenv import load_dotenv
from google.adk.agents import Agent
from google.adk.runners import Runner
from google.adk.sessions import DatabaseSessionService
from google.genai import types

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent
APP_NAME = "internal_chatbot"
DEFAULT_MODEL = "gemini-3.6-flash"

SESSIONS_DB_PATH = BASE_DIR / "sessions.db"
METADATA_DB_PATH = BASE_DIR / "session_metadata.db"
DB_URL = f"sqlite+aiosqlite:///{SESSIONS_DB_PATH.as_posix()}"

session_service = DatabaseSessionService(db_url=DB_URL)

SYSTEM_INSTRUCTION = """You are Aether, an intelligent, helpful, and versatile AI workspace assistant.
Provide clear, accurate, well-structured responses.
When asked for data visualizations, output valid Chart.js JSON inside a ```chart code block.
When asked for architecture or flow diagrams, output valid Mermaid syntax inside a ```mermaid code block.
When asked to build UI components or webpages, provide complete, clean HTML/CSS/JS inside an ```html code block."""


def _init_metadata_db():
    with sqlite3.connect(METADATA_DB_PATH) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS session_metadata (
                session_id TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                custom_title TEXT,
                is_pinned INTEGER NOT NULL DEFAULT 0,
                pinned_at REAL
            )
        """)
        existing_cols = {
            row[1] for row in conn.execute("PRAGMA table_info(session_metadata)").fetchall()
        }
        if "custom_title" not in existing_cols:
            conn.execute("ALTER TABLE session_metadata ADD COLUMN custom_title TEXT")
        if "is_pinned" not in existing_cols:
            conn.execute("ALTER TABLE session_metadata ADD COLUMN is_pinned INTEGER NOT NULL DEFAULT 0")
        if "pinned_at" not in existing_cols:
            conn.execute("ALTER TABLE session_metadata ADD COLUMN pinned_at REAL")


_init_metadata_db()


def _format_title(text: str, filename: Optional[str] = None) -> str:
    clean = " ".join((text or "").strip().split())
    if not clean and filename:
        clean = f"📎 {filename}"
    if not clean:
        return ""
    return (clean[:45] + "…") if len(clean) > 45 else clean


def _save_default_title_if_missing(user_id: str, session_id: str, title: str):
    if not title:
        return
    with sqlite3.connect(METADATA_DB_PATH) as conn:
        conn.execute(
            """
            INSERT INTO session_metadata (session_id, user_id, custom_title, is_pinned, pinned_at)
            VALUES (?, ?, ?, 0, NULL)
            ON CONFLICT(session_id) DO UPDATE SET
                custom_title = COALESCE(NULLIF(session_metadata.custom_title, ''), excluded.custom_title)
            """,
            (session_id, user_id, title),
        )


def _get_runner(model_name: str) -> Runner:
    chosen_model = (model_name or DEFAULT_MODEL).strip()
    agent = Agent(
        name="aether_assistant",
        model=chosen_model,
        instruction=SYSTEM_INSTRUCTION,
    )
    return Runner(
        agent=agent,
        app_name=APP_NAME,
        session_service=session_service,
    )


def _extract_text(event) -> str:
    if not event or not getattr(event, "content", None):
        return ""
    parts = getattr(event.content, "parts", None) or []
    texts = [p.text for p in parts if getattr(p, "text", None)]
    return "".join(texts)


def _build_user_content(
    text: str,
    file_bytes: Optional[bytes] = None,
    mime_type: Optional[str] = None,
    filename: Optional[str] = None,
) -> types.Content:
    parts = []
    if file_bytes and mime_type:
        parts.append(
            types.Part.from_bytes(
                data=file_bytes,
                mime_type=mime_type,
            )
        )
        if not text:
            text = f"Please analyze the attached file: {filename or 'attachment'}"
    if text:
        parts.append(types.Part.from_text(text=text))
    return types.Content(role="user", parts=parts)


async def create_session(user_id: str) -> str:
    session = await session_service.create_session(
        app_name=APP_NAME,
        user_id=user_id,
    )
    with sqlite3.connect(METADATA_DB_PATH) as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO session_metadata (session_id, user_id, custom_title, is_pinned, pinned_at)
            VALUES (?, ?, NULL, 0, NULL)
            """,
            (session.id, user_id),
        )
    return session.id


async def list_sessions(user_id: str) -> list[dict]:
    resp = await session_service.list_sessions(
        app_name=APP_NAME,
        user_id=user_id,
    )
    adk_sessions = getattr(resp, "sessions", None) or []

    with sqlite3.connect(METADATA_DB_PATH) as conn:
        rows = conn.execute(
            "SELECT session_id, custom_title, is_pinned, pinned_at FROM session_metadata WHERE user_id = ?",
            (user_id,),
        ).fetchall()

    meta_map = {
        r[0]: {
            "custom_title": r[1],
            "is_pinned": bool(r[2]),
            "pinned_at": r[3] or 0.0,
        }
        for r in rows
    }

    result = []
    for s in adk_sessions:
        meta = meta_map.get(s.id, {})
        title = (meta.get("custom_title") or "").strip()

        # Check ADK session state if present
        if not title and isinstance(getattr(s, "state", None), dict):
            title = (s.state.get("title") or "").strip()

        # Backfill title from first user message for existing sessions
        if not title:
            full_session = await session_service.get_session(
                app_name=APP_NAME,
                user_id=user_id,
                session_id=s.id,
            )
            events = getattr(full_session, "events", None) or []
            for ev in events:
                if getattr(ev, "author", "") == "user":
                    first_txt = _extract_text(ev).strip()
                    if first_txt:
                        title = _format_title(first_txt)
                        _save_default_title_if_missing(user_id, s.id, title)
                        break

        if not title:
            title = "New Chat"

        last_update = getattr(s, "last_update_time", 0.0) or 0.0
        result.append(
            {
                "id": s.id,
                "title": title,
                "pinned": meta.get("is_pinned", False),
                "pinned_at": meta.get("pinned_at", 0.0),
                "updated_at": last_update,
            }
        )

    result.sort(
        key=lambda item: (
            1 if item["pinned"] else 0,
            item["pinned_at"] if item["pinned"] else 0.0,
            item["updated_at"],
        ),
        reverse=True,
    )
    return result


async def rename_session(user_id: str, session_id: str, new_title: str) -> bool:
    session = await session_service.get_session(
        app_name=APP_NAME,
        user_id=user_id,
        session_id=session_id,
    )
    if not session:
        return False

    clean_title = new_title.strip()[:80]
    with sqlite3.connect(METADATA_DB_PATH) as conn:
        conn.execute(
            """
            INSERT INTO session_metadata (session_id, user_id, custom_title, is_pinned, pinned_at)
            VALUES (?, ?, ?, 0, NULL)
            ON CONFLICT(session_id) DO UPDATE SET custom_title = excluded.custom_title
            """,
            (session_id, user_id, clean_title),
        )
    return True


async def pin_session(user_id: str, session_id: str, pinned: bool) -> bool:
    session = await session_service.get_session(
        app_name=APP_NAME,
        user_id=user_id,
        session_id=session_id,
    )
    if not session:
        return False

    pinned_val = 1 if pinned else 0
    pinned_ts = time.time() if pinned else None

    with sqlite3.connect(METADATA_DB_PATH) as conn:
        conn.execute(
            """
            INSERT INTO session_metadata (session_id, user_id, custom_title, is_pinned, pinned_at)
            VALUES (?, ?, NULL, ?, ?)
            ON CONFLICT(session_id) DO UPDATE SET
                is_pinned = excluded.is_pinned,
                pinned_at = excluded.pinned_at
            """,
            (session_id, user_id, pinned_val, pinned_ts),
        )
    return True


async def delete_session(user_id: str, session_id: str) -> bool:
    session = await session_service.get_session(
        app_name=APP_NAME,
        user_id=user_id,
        session_id=session_id,
    )
    if not session:
        return False

    await session_service.delete_session(
        app_name=APP_NAME,
        user_id=user_id,
        session_id=session_id,
    )
    with sqlite3.connect(METADATA_DB_PATH) as conn:
        conn.execute(
            "DELETE FROM session_metadata WHERE session_id = ? AND user_id = ?",
            (session_id, user_id),
        )
    return True


async def get_messages(user_id: str, session_id: str) -> list[dict]:
    session = await session_service.get_session(
        app_name=APP_NAME,
        user_id=user_id,
        session_id=session_id,
    )
    if not session:
        return []

    messages = []
    for ev in getattr(session, "events", None) or []:
        text = _extract_text(ev).strip()
        if not text:
            continue
        author = getattr(ev, "author", "")
        role = "user" if author == "user" else "assistant"
        messages.append({"role": role, "text": text})
    return messages


async def send_message(
    user_id: str,
    session_id: str,
    text: str,
    model_name: str = DEFAULT_MODEL,
    file_bytes: Optional[bytes] = None,
    mime_type: Optional[str] = None,
    filename: Optional[str] = None,
) -> str:
    _save_default_title_if_missing(user_id, session_id, _format_title(text, filename))

    runner = _get_runner(model_name)
    user_content = _build_user_content(text, file_bytes, mime_type, filename)

    final_reply = ""
    async for event in runner.run_async(
        user_id=user_id,
        session_id=session_id,
        new_message=user_content,
    ):
        if event.is_final_response():
            piece = _extract_text(event)
            if piece:
                final_reply = piece

    return final_reply


async def stream_message(
    user_id: str,
    session_id: str,
    text: str,
    model_name: str = DEFAULT_MODEL,
    file_bytes: Optional[bytes] = None,
    mime_type: Optional[str] = None,
    filename: Optional[str] = None,
) -> AsyncGenerator[dict, None]:
    _save_default_title_if_missing(user_id, session_id, _format_title(text, filename))

    runner = _get_runner(model_name)
    user_content = _build_user_content(text, file_bytes, mime_type, filename)

    streamed_any = False
    async for event in runner.run_async(
        user_id=user_id,
        session_id=session_id,
        new_message=user_content,
    ):
        piece = _extract_text(event)
        if not piece:
            continue

        if getattr(event, "partial", False):
            streamed_any = True
            yield {"type": "chunk", "text": piece}
        elif not streamed_any:
            streamed_any = True
            yield {"type": "chunk", "text": piece}

    yield {"type": "done"}