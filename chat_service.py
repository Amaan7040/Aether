from dotenv import load_dotenv

load_dotenv("internal_chatbot/.env")

from google.adk.runners import Runner
from google.adk.sessions import DatabaseSessionService
from google.genai import types

from internal_chatbot.agent import get_agent

APP_NAME = "internal_chatbot"

# Sessions SQLite DB mein store honge
session_service = DatabaseSessionService(db_url="sqlite+aiosqlite:///./sessions.db")

# Har model ke liye Runner cache taaki baar-baar re-initialize na ho
_runners: dict[str, Runner] = {}

def _get_runner(model_name: str) -> Runner:
    if model_name not in _runners:
        agent = get_agent(model_name)
        _runners[model_name] = Runner(
            agent=agent,
            app_name=APP_NAME,
            session_service=session_service,
        )
    return _runners[model_name]


async def create_session(user_id: str) -> str:
    session = await session_service.create_session(app_name=APP_NAME, user_id=user_id)
    return session.id


async def send_message(
    user_id: str,
    session_id: str,
    text: str,
    model_name: str = "gemini-3.6-flash",
    file_bytes: bytes | None = None,
    mime_type: str | None = None,
    filename: str | None = None,
) -> str:
    parts = []
    
    # Agar image ya PDF/document attach kiya gaya hai
    if file_bytes and mime_type:
        parts.append(types.Part.from_bytes(data=file_bytes, mime_type=mime_type))
    
    prompt_text = text.strip() if text else f"Analyze this attached file: {filename}"
    parts.append(types.Part(text=prompt_text))

    message = types.Content(role="user", parts=parts)
    runner = _get_runner(model_name)

    reply = ""
    async for event in runner.run_async(
        user_id=user_id, session_id=session_id, new_message=message
    ):
        if event.is_final_response():
            reply = _event_text(event)
    return reply


async def get_messages(user_id: str, session_id: str) -> list[dict]:
    session = await session_service.get_session(
        app_name=APP_NAME, user_id=user_id, session_id=session_id
    )
    if not session:
        return []
    messages = []
    for event in session.events:
        text = _event_text(event)
        has_media = any(
            getattr(p, "inline_data", None) for p in (event.content.parts if event.content else [])
        )
        if text or has_media:
            role = "user" if event.author == "user" else "assistant"
            display_text = text if text else "📎 [Attached File]"
            if has_media and text:
                display_text = f"📎 *[Attachment included]*\n\n{text}"
            messages.append({"role": role, "text": display_text})
    return messages


async def list_sessions(user_id: str) -> list[dict]:
    response = await session_service.list_sessions(app_name=APP_NAME, user_id=user_id)
    sessions = sorted(response.sessions, key=lambda s: s.last_update_time, reverse=True)

    result = []
    for s in sessions:
        messages = await get_messages(user_id, s.id)
        title = messages[0]["text"].replace("📎 *[Attachment included]*\n\n", "")[:38] if messages else "New Chat"
        result.append({"id": s.id, "title": title})
    return result


def _event_text(event) -> str:
    if not event.content or not event.content.parts:
        return ""
    return "".join(part.text or "" for part in event.content.parts)