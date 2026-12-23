"""Chat WebSocket router for real-time streaming"""

import asyncio
import logging
from typing import Optional, List, Dict, Any
from datetime import datetime

from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Depends, HTTPException
from sqlalchemy.orm import Session
import uuid

from ..config import Config
from ..database import (
    User, ChatSession, ChatMessage, CommandExecution, get_db, SessionLocal
)
from ..auth import verify_websocket_token, get_current_user
from ..core.llm import LLMConnector
from ..core.executor import Executor
from ..core.streaming_parser import StreamingParser, ActionType
from ..core.permissions import PermissionManager
from ..documents.indexer import DocumentIndexer
from .documents_router import get_indexer
from ..websocket.manager import manager

logger = logging.getLogger(__name__)
router = APIRouter(tags=["chat"])

# System prompt for bash command generation
SYSTEM_PROMPT = """You are GuatX, an intelligent assistant that helps users with system administration, development, and Docker tasks.

When the user asks you to perform system operations:
- Generate bash commands using the BASH: prefix
- Analyze command output and provide insights
- You can chain multiple commands

Examples:
- To list files: BASH: ls -la
- To check Docker: BASH: docker ps -a
- To view logs: BASH: docker logs --tail 100 container_name
- To run a script: BASH: python script.py

For file operations:
- To read a file: READ_FILE: /path/to/file
- To write a file:
  WRITE_FILE: /path/to/file
  ```
  file content here
  ```

Always explain what you're doing and why. Be helpful and concise."""


def get_system_prompt_with_context(context: str = "", workspace_path: str = None) -> str:
    """Build system prompt with optional document context and workspace path"""
    prompt = SYSTEM_PROMPT

    # Add workspace context if provided
    if workspace_path:
        prompt += f"""

## Working Directory
You are working in: {workspace_path}
All relative paths and commands will be executed from this directory.
When listing files or running commands, use this as the base path unless the user specifies otherwise.
For example, to list files in the current workspace: BASH: ls -la"""

    # Add document context if provided
    if context:
        prompt += f"""

## Relevant Documentation Context
{context}

Use the above context to provide more accurate and helpful responses."""

    return prompt


@router.websocket("/ws/chat/{session_id}")
async def websocket_chat(
    websocket: WebSocket,
    session_id: str,
    token: Optional[str] = None,
    workspace: Optional[str] = None,  # 'true' for workspace mode, None/other for chat
    workspace_path: Optional[str] = None  # Working directory for workspace
):
    """WebSocket endpoint for real-time chat"""
    db = SessionLocal()
    task: Optional[asyncio.Task] = None  # answer in progress

    # Determine if this is a workspace session (can execute commands)
    is_workspace = workspace == 'true' or session_id.startswith('workspace_')

    try:
        # Authenticate
        if not token:
            await websocket.close(code=4001, reason="Token required")
            return

        user = verify_websocket_token(token, db)
        if not user:
            await websocket.close(code=4001, reason="Invalid token")
            return

        # Get existing session (another user's session is refused)
        chat_session = db.query(ChatSession).filter(
            ChatSession.session_id == session_id
        ).first()
        if chat_session and chat_session.user_id != user.id:
            await websocket.close(code=4003, reason="Access denied")
            return

        # Connect
        if not await manager.connect(websocket, session_id, user.id):
            return

        # Initialize components
        llm = LLMConnector(Config)

        # Only initialize executor for workspace sessions
        executor = None
        parser = None
        if is_workspace:
            working_dir = workspace_path or Config.DATA_DIR
            permission_manager = PermissionManager(Config, working_directory=working_dir)
            executor = Executor(permission_manager, working_dir, new_session=True)
            parser = StreamingParser()

        # Initialize indexer if available
        indexer = None
        try:
            indexer = await asyncio.to_thread(get_indexer)
        except Exception as e:
            logger.warning(f"Could not initialize document indexer: {e}")

        # Create session if needed
        if not chat_session:
            chat_session = ChatSession(
                session_id=session_id,
                user_id=user.id,
                is_workspace=is_workspace,
                workspace_path=workspace_path,
                title="Workspace" if is_workspace else "Chat"
            )
            db.add(chat_session)
            db.commit()
            logger.info(f"Created new session: {session_id} for user {user.id} (workspace={is_workspace})")
        elif chat_session.is_workspace is None:
            # Update existing session with workspace info if not set
            chat_session.is_workspace = is_workspace
            chat_session.workspace_path = workspace_path
            db.commit()
            logger.info(f"Updated session {session_id} with workspace info")

        # Load message history
        messages = db.query(ChatMessage).filter(
            ChatMessage.session_id == session_id
        ).order_by(ChatMessage.timestamp).all()

        conversation_history = [
            {"role": msg.role, "content": msg.content}
            for msg in messages
        ]

        await manager.send_status(session_id, "connected")

        async def answer(user_input: str, previous: Optional[asyncio.Task]):
            """Save and process one user message, after the previous one"""
            if previous and not previous.done():
                await previous

            try:
                # Save user message
                user_msg = ChatMessage(
                    session_id=session_id,
                    role="user",
                    content=user_input
                )
                db.add(user_msg)

                # Update session title from first message if still default
                if chat_session.title in ("Chat", "Workspace", "New Chat"):
                    # Use first 50 chars of first message as title
                    new_title = user_input[:50].strip()
                    if len(user_input) > 50:
                        new_title += "..."
                    chat_session.title = new_title
                    logger.info(f"Updated session title to: {new_title}")

                db.commit()

                # Process message
                await process_message(
                    session_id=session_id,
                    user_id=user.id,
                    user_input=user_input,
                    conversation_history=conversation_history,
                    llm=llm,
                    executor=executor,
                    parser=parser,
                    indexer=indexer,
                    db=db,
                    is_workspace=is_workspace,
                    workspace_path=workspace_path
                )
            except Exception as e:
                logger.error(f"Message processing error: {e}")
                db.rollback()
                await manager.send_error(session_id, str(e))

        # Main message loop
        while True:
            data = await websocket.receive_json()

            if data.get("type") == "message":
                user_input = data.get("content", "").strip()
                if not user_input:
                    continue

                # Answer in a task, so that a "stop" can still be received
                task = asyncio.create_task(answer(user_input, task))

            elif data.get("type") == "stop":
                if task:
                    task.cancel()

            elif data.get("type") == "search":
                # Document search
                query = data.get("query", "")
                if indexer and query:
                    results = await asyncio.to_thread(indexer.search, query, k=5, filter_user=user.id)
                    await manager.send_search_results(session_id, results)

            elif data.get("type") == "ping":
                await manager.send_json(session_id, {"type": "pong"})

    except WebSocketDisconnect:
        logger.info(f"WebSocket disconnected: {session_id}")
    except Exception as e:
        logger.error(f"WebSocket error: {e}")
        await manager.send_error(session_id, str(e))
    finally:
        await manager.disconnect(session_id, websocket)
        if task:
            # Let the answer in progress finish and be saved
            await asyncio.wait([task])
        db.close()


async def end_with_newline(stream):
    """The parser reads whole lines: make sure the last one is complete"""
    async for chunk in stream:
        yield chunk
    yield "\n"


async def process_message(
    session_id: str,
    user_id: str,
    user_input: str,
    conversation_history: List[Dict[str, str]],
    llm: LLMConnector,
    executor: Optional[Executor],
    parser: Optional[StreamingParser],
    indexer: Optional[DocumentIndexer],
    db: Session,
    is_workspace: bool = False,
    workspace_path: str = None
):
    """Process a user message with streaming execution"""

    llm.set_model(Config.LLM_MODEL)  # may have been changed since the connection
    await manager.send_status(session_id, "processing")

    # Search for relevant documents
    context_text = ""
    if indexer:
        try:
            # Generate search query from user input
            results = await asyncio.to_thread(indexer.search, user_input, k=3, filter_user=user_id)
            if results:
                context_text = "\n\n---\n\n".join([r["content"] for r in results])
                logger.info(f"Found {len(results)} relevant documents for context")
        except Exception as e:
            logger.warning(f"Document search failed: {e}")

    # Build messages with appropriate system prompt
    if is_workspace:
        system_prompt = get_system_prompt_with_context(context_text, workspace_path)
    else:
        # Chat mode - no command execution, just helpful assistant
        system_prompt = """You are GuatX, a helpful AI assistant. You can have conversations, answer questions, explain concepts, and help with various tasks.

Note: This is a chat-only session. You cannot execute commands or modify files. If the user needs to run commands, suggest they create a Workspace session instead.

Be helpful, concise, and informative."""
        if context_text:
            system_prompt += f"\n\n## Relevant Documentation Context\n{context_text}\n\nUse the above context to provide more accurate responses."

    messages = [{"role": "system", "content": system_prompt}]

    # Add conversation history (last 10 messages)
    messages.extend(conversation_history[-10:])

    # Add current message
    messages.append({"role": "user", "content": user_input})
    conversation_history.append({"role": "user", "content": user_input})

    # Streaming execution loop
    max_iterations = Config.MAX_ITERATIONS if is_workspace else 1  # Only 1 iteration for chat mode
    iteration = 0
    full_response = ""
    stopped = False

    while iteration < max_iterations:
        iteration += 1
        if parser:
            parser.reset()
        current_chunk = ""

        try:
            stream = llm.chat_async(messages, stream=True)
            if is_workspace:
                stream = end_with_newline(stream)
            async for chunk in stream:
                current_chunk += chunk
                full_response += chunk

                # Send chunk to client
                await manager.send_chunk(session_id, chunk)

                # Only check for actions in workspace mode
                if is_workspace and parser and executor:
                    text, action = parser.process_chunk(chunk)

                    if action and action.is_valid():
                        # Notify client of action
                        await manager.send_action(
                            session_id,
                            action.action_type.value,
                            action.content
                        )

                        # Execute action
                        if action.action_type == ActionType.BASH:
                            result = await asyncio.to_thread(executor.execute_bash, action.content)

                            # Save execution to database
                            execution = CommandExecution(
                                session_id=session_id,
                                command=action.content,
                                output=result.output,
                                error=result.error,
                                return_code=result.metadata.get("return_code"),
                                execution_time=result.metadata.get("execution_time")
                            )
                            db.add(execution)
                            db.commit()

                            # Send result to client
                            await manager.send_execution_result(
                                session_id,
                                result.success,
                                result.output,
                                result.error
                            )

                            # Add result to context and continue
                            output_msg = f"[OUTPUT]:\n{result.output}"
                            if result.error:
                                output_msg += f"\n[ERROR]:\n{result.error}"
                            output_msg += "\n\nContinue based on the output above."

                            messages.append({"role": "assistant", "content": current_chunk})
                            messages.append({"role": "user", "content": output_msg})

                            # Reset for next iteration
                            current_chunk = ""
                            break

                        elif action.action_type == ActionType.WRITE_FILE:
                            path = action.metadata.get("path", "")
                            result = executor.write_file(path, action.content)

                            await manager.send_execution_result(
                                session_id,
                                result.success,
                                result.output,
                                result.error
                            )

                            messages.append({"role": "assistant", "content": current_chunk})
                            messages.append({
                                "role": "user",
                                "content": f"File operation result: {result.output or result.error}\nContinue."
                            })
                            current_chunk = ""
                            break

                        elif action.action_type == ActionType.READ_FILE:
                            result = executor.read_file(action.content)

                            await manager.send_execution_result(
                                session_id,
                                result.success,
                                result.output[:2000] if result.success else "",
                                result.error
                            )

                            messages.append({"role": "assistant", "content": current_chunk})
                            file_content = result.output[:2000] if result.success else result.error
                            messages.append({
                                "role": "user",
                                "content": f"File content:\n{file_content}\nContinue."
                            })
                            current_chunk = ""
                            break

            else:
                # No action detected, response complete
                break

        except asyncio.CancelledError:
            # "stop" received
            if executor:
                executor.stop()
            stopped = True
            break

        except Exception as e:
            logger.error(f"Error in streaming loop: {e}")
            await manager.send_error(session_id, str(e))
            break

    # Save assistant response
    if full_response.strip():
        assistant_msg = ChatMessage(
            session_id=session_id,
            role="assistant",
            content=full_response
        )
        db.add(assistant_msg)
        db.commit()

        conversation_history.append({"role": "assistant", "content": full_response})

    if stopped:
        await manager.send_stopped(session_id)
    await manager.send_complete(session_id)


# REST endpoints for session management

@router.get("/api/chat/sessions")
async def get_sessions(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Get all chat sessions for current user"""
    sessions = db.query(ChatSession).filter(
        ChatSession.user_id == user.id
    ).order_by(ChatSession.updated_at.desc()).all()

    return [
        {
            "session_id": s.session_id,
            "title": s.title,
            "is_workspace": getattr(s, 'is_workspace', False) or False,
            "workspace_path": getattr(s, 'workspace_path', None),
            "created_at": s.created_at.isoformat(),
            "updated_at": s.updated_at.isoformat()
        }
        for s in sessions
    ]


@router.get("/api/chat/sessions/{session_id}/messages")
async def get_session_messages(
    session_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Get messages for a specific session"""
    session = db.query(ChatSession).filter(
        ChatSession.session_id == session_id,
        ChatSession.user_id == user.id
    ).first()

    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    messages = db.query(ChatMessage).filter(
        ChatMessage.session_id == session_id
    ).order_by(ChatMessage.timestamp).all()

    return [
        {
            "id": m.id,
            "role": m.role,
            "content": m.content,
            "timestamp": m.timestamp.isoformat()
        }
        for m in messages
    ]


@router.delete("/api/chat/sessions/{session_id}")
async def delete_session(
    session_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Delete a chat session"""
    session = db.query(ChatSession).filter(
        ChatSession.session_id == session_id,
        ChatSession.user_id == user.id
    ).first()

    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    # Delete all messages in the session first
    db.query(ChatMessage).filter(
        ChatMessage.session_id == session_id
    ).delete()

    # Delete command executions
    db.query(CommandExecution).filter(
        CommandExecution.session_id == session_id
    ).delete()

    # Delete the session
    db.delete(session)
    db.commit()

    return {"message": "Session deleted"}


@router.delete("/api/chat/messages/{message_id}")
async def delete_message(
    message_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Delete a specific message"""
    message = db.query(ChatMessage).filter(
        ChatMessage.id == message_id
    ).first()

    if not message:
        raise HTTPException(status_code=404, detail="Message not found")

    # Verify the message belongs to a session owned by the user
    session = db.query(ChatSession).filter(
        ChatSession.session_id == message.session_id,
        ChatSession.user_id == user.id
    ).first()

    if not session:
        raise HTTPException(status_code=403, detail="Access denied")

    db.delete(message)
    db.commit()

    return {"message": "Message deleted"}
