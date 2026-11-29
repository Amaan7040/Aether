import hashlib
import json
import secrets
import sqlite3
from pathlib import Path
from typing import Optional

from fastapi import Cookie, FastAPI, File, Form, HTTPException, Response, UploadFile
from fastapi.responses import HTMLResponse, StreamingResponse
from pydantic import BaseModel

import chat_service

app = FastAPI(title="Aether AI")
BASE_DIR = Path(__file__).resolve().parent

USER_DB = BASE_DIR / "users.db"


def init_user_db():
    with sqlite3.connect(USER_DB) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id TEXT PRIMARY KEY,
                username TEXT UNIQUE NOT NULL,
                email TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS auth_tokens (
                token TEXT PRIMARY KEY,
                user_id TEXT NOT NULL,
                username TEXT NOT NULL
            )
        """)


init_user_db()


def hash_password(password: str) -> str:
    return hashlib.sha256(password.encode()).hexdigest()


def get_current_user(auth_token: Optional[str] = Cookie(default=None)):
    if not auth_token:
        return None
    with sqlite3.connect(USER_DB) as conn:
        row = conn.execute(
            "SELECT user_id, username FROM auth_tokens WHERE token = ?", (auth_token,)
        ).fetchone()
    if row:
        return {"user_id": row[0], "username": row[1]}
    return None


class AuthPayload(BaseModel):
    username: str
    email: Optional[str] = ""
    password: str


class RenameSessionPayload(BaseModel):
    title: str


class PinSessionPayload(BaseModel):
    pinned: bool


@app.get("/", response_class=HTMLResponse)
@app.get("/c/{session_id}", response_class=HTMLResponse)
async def serve_ui(session_id: Optional[str] = None):
    html_file = BASE_DIR / "templates" / "index.html"
    return HTMLResponse(content=html_file.read_text(encoding="utf-8"))


@app.post("/api/signup")
async def signup(payload: AuthPayload, response: Response):
    if not payload.username or not payload.email or not payload.password:
        raise HTTPException(status_code=400, detail="All fields are required.")
    user_id = f"usr_{secrets.token_hex(8)}"
    try:
        with sqlite3.connect(USER_DB) as conn:
            conn.execute(
                "INSERT INTO users (id, username, email, password_hash) VALUES (?, ?, ?, ?)",
                (user_id, payload.username.strip(), payload.email.strip().lower(), hash_password(payload.password)),
            )
            token = secrets.token_urlsafe(32)
            conn.execute(
                "INSERT INTO auth_tokens (token, user_id, username) VALUES (?, ?, ?)",
                (token, user_id, payload.username.strip()),
            )
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=400, detail="Username or Email already exists.")

    response.set_cookie(key="auth_token", value=token, httponly=True, samesite="lax", max_age=86400 * 7)
    return {"user_id": user_id, "username": payload.username.strip()}


@app.post("/api/login")
async def login(payload: AuthPayload, response: Response):
    with sqlite3.connect(USER_DB) as conn:
        row = conn.execute(
            "SELECT id, username, password_hash FROM users WHERE username = ? OR email = ?",
            (payload.username.strip(), payload.username.strip().lower()),
        ).fetchone()

        if not row or row[2] != hash_password(payload.password):
            raise HTTPException(status_code=401, detail="Invalid credentials.")

        token = secrets.token_urlsafe(32)
        conn.execute(
            "INSERT INTO auth_tokens (token, user_id, username) VALUES (?, ?, ?)",
            (token, row[0], row[1]),
        )

    response.set_cookie(key="auth_token", value=token, httponly=True, samesite="lax", max_age=86400 * 7)
    return {"user_id": row[0], "username": row[1]}


@app.post("/api/logout")
async def logout(response: Response, auth_token: Optional[str] = Cookie(default=None)):
    if auth_token:
        with sqlite3.connect(USER_DB) as conn:
            conn.execute("DELETE FROM auth_tokens WHERE token = ?", (auth_token,))
    response.delete_cookie("auth_token")
    return {"status": "logged_out"}


@app.get("/api/me")
async def me(auth_token: Optional[str] = Cookie(default=None)):
    user = get_current_user(auth_token)
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return user


# --- Session Endpoints ---
@app.get("/api/sessions")
async def api_list_sessions(auth_token: Optional[str] = Cookie(default=None)):
    user = get_current_user(auth_token)
    if not user:
        raise HTTPException(status_code=401, detail="Unauthorized")
    sessions = await chat_service.list_sessions(user["user_id"])
    return {"sessions": sessions}


@app.post("/api/sessions")
async def api_create_session(auth_token: Optional[str] = Cookie(default=None)):
    user = get_current_user(auth_token)
    if not user:
        raise HTTPException(status_code=401, detail="Unauthorized")
    session_id = await chat_service.create_session(user["user_id"])
    return {"session_id": session_id}


@app.patch("/api/sessions/{session_id}")
async def api_rename_session(
    session_id: str,
    payload: RenameSessionPayload,
    auth_token: Optional[str] = Cookie(default=None),
):
    user = get_current_user(auth_token)
    if not user:
        raise HTTPException(status_code=401, detail="Unauthorized")
    if not payload.title or not payload.title.strip():
        raise HTTPException(status_code=400, detail="Title cannot be empty.")

    updated = await chat_service.rename_session(user["user_id"], session_id, payload.title)
    if not updated:
        raise HTTPException(status_code=404, detail="Session not found")
    return {"status": "renamed", "session_id": session_id}


@app.patch("/api/sessions/{session_id}/pin")
async def api_pin_session(
    session_id: str,
    payload: PinSessionPayload,
    auth_token: Optional[str] = Cookie(default=None),
):
    user = get_current_user(auth_token)
    if not user:
        raise HTTPException(status_code=401, detail="Unauthorized")

    updated = await chat_service.pin_session(user["user_id"], session_id, payload.pinned)
    if not updated:
        raise HTTPException(status_code=404, detail="Session not found")
    return {"status": "pinned" if payload.pinned else "unpinned", "session_id": session_id}


@app.delete("/api/sessions/{session_id}")
async def api_delete_session(session_id: str, auth_token: Optional[str] = Cookie(default=None)):
    user = get_current_user(auth_token)
    if not user:
        raise HTTPException(status_code=401, detail="Unauthorized")

    deleted = await chat_service.delete_session(user["user_id"], session_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Session not found")
    return {"status": "deleted", "session_id": session_id}


@app.get("/api/sessions/{session_id}/messages")
async def api_get_messages(session_id: str, auth_token: Optional[str] = Cookie(default=None)):
    user = get_current_user(auth_token)
    if not user:
        raise HTTPException(status_code=401, detail="Unauthorized")
    messages = await chat_service.get_messages(user["user_id"], session_id)
    return {"messages": messages}


# --- Chat Endpoints (Standard + SSE Streaming) ---
@app.post("/api/chat")
async def api_chat(
    text: str = Form(""),
    session_id: str = Form(""),
    model: str = Form("gemini-3.6-flash"),
    file: Optional[UploadFile] = File(None),
    auth_token: Optional[str] = Cookie(default=None),
):
    user = get_current_user(auth_token)
    if not user:
        raise HTTPException(status_code=401, detail="Unauthorized")

    if not session_id:
        session_id = await chat_service.create_session(user["user_id"])

    file_bytes = None
    mime_type = None
    filename = None

    if file and file.filename:
        file_bytes = await file.read()
        mime_type = file.content_type or "application/octet-stream"
        filename = file.filename

    reply = await chat_service.send_message(
        user_id=user["user_id"],
        session_id=session_id,
        text=text,
        model_name=model,
        file_bytes=file_bytes,
        mime_type=mime_type,
        filename=filename,
    )
    return {"session_id": session_id, "reply": reply}


@app.post("/api/chat/stream")
async def api_chat_stream(
    text: str = Form(""),
    session_id: str = Form(""),
    model: str = Form("gemini-3.6-flash"),
    file: Optional[UploadFile] = File(None),
    auth_token: Optional[str] = Cookie(default=None),
):
    user = get_current_user(auth_token)
    if not user:
        raise HTTPException(status_code=401, detail="Unauthorized")

    if not session_id:
        session_id = await chat_service.create_session(user["user_id"])

    file_bytes = None
    mime_type = None
    filename = None

    if file and file.filename:
        file_bytes = await file.read()
        mime_type = file.content_type or "application/octet-stream"
        filename = file.filename

    async def event_generator():
        yield f"data: {json.dumps({'type': 'session', 'session_id': session_id})}\n\n"
        try:
            async for item in chat_service.stream_message(
                user_id=user["user_id"],
                session_id=session_id,
                text=text,
                model_name=model,
                file_bytes=file_bytes,
                mime_type=mime_type,
                filename=filename,
            ):
                yield f"data: {json.dumps(item)}\n\n"
        except Exception as exc:
            yield f"data: {json.dumps({'type': 'error', 'detail': str(exc)})}\n\n"

    return StreamingResponse(event_generator(), media_type="text/event-stream")