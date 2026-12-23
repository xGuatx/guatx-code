"""WebSocket connection manager for real-time chat"""

import asyncio
import logging
from typing import Dict, List, Optional, Any
from fastapi import WebSocket
from dataclasses import dataclass, field
from datetime import datetime

logger = logging.getLogger(__name__)


@dataclass
class Connection:
    """Represents a WebSocket connection"""
    websocket: WebSocket
    user_id: str
    session_id: str
    connected_at: datetime = field(default_factory=datetime.utcnow)
    last_activity: datetime = field(default_factory=datetime.utcnow)


class ConnectionManager:
    """Manages WebSocket connections for chat sessions"""

    def __init__(self):
        # session_id -> Connection
        self.active_connections: Dict[str, Connection] = {}
        # user_id -> list of session_ids
        self.user_sessions: Dict[str, List[str]] = {}
        # Lock for thread-safe operations
        self._lock = asyncio.Lock()

    async def connect(
        self,
        websocket: WebSocket,
        session_id: str,
        user_id: str
    ) -> bool:
        """
        Accept and register a new WebSocket connection.

        Args:
            websocket: The WebSocket connection
            session_id: Chat session ID
            user_id: User ID

        Returns:
            True if connection successful
        """
        try:
            await websocket.accept()

            async with self._lock:
                # Store connection
                self.active_connections[session_id] = Connection(
                    websocket=websocket,
                    user_id=user_id,
                    session_id=session_id
                )

                # Track user sessions
                if user_id not in self.user_sessions:
                    self.user_sessions[user_id] = []
                self.user_sessions[user_id].append(session_id)

            logger.info(f"WebSocket connected: session={session_id}, user={user_id}")
            return True

        except Exception as e:
            logger.error(f"WebSocket connection error: {e}")
            return False

    async def disconnect(self, session_id: str, websocket: WebSocket):
        """
        Remove a WebSocket connection.

        Args:
            session_id: Chat session ID
            websocket: The closed connection (the session may already have a newer one)
        """
        async with self._lock:
            if session_id in self.active_connections and self.active_connections[session_id].websocket is websocket:
                conn = self.active_connections[session_id]
                user_id = conn.user_id

                # Remove from active connections
                del self.active_connections[session_id]

                # Remove from user sessions
                if user_id in self.user_sessions:
                    self.user_sessions[user_id] = [
                        s for s in self.user_sessions[user_id] if s != session_id
                    ]
                    if not self.user_sessions[user_id]:
                        del self.user_sessions[user_id]

                logger.info(f"WebSocket disconnected: session={session_id}")

    def is_connected(self, session_id: str) -> bool:
        """Check if a session is connected"""
        return session_id in self.active_connections

    def get_connection(self, session_id: str) -> Optional[Connection]:
        """Get connection by session ID"""
        return self.active_connections.get(session_id)

    async def send_json(self, session_id: str, data: Dict[str, Any]) -> bool:
        """
        Send JSON data to a specific session.

        Args:
            session_id: Target session ID
            data: JSON-serializable data

        Returns:
            True if sent successfully
        """
        if session_id not in self.active_connections:
            return False

        try:
            conn = self.active_connections[session_id]
            await conn.websocket.send_json(data)
            conn.last_activity = datetime.utcnow()
            return True
        except Exception as e:
            logger.error(f"Error sending to session {session_id}: {e}")
            await self.disconnect(session_id, conn.websocket)
            return False

    async def send_chunk(self, session_id: str, chunk: str) -> bool:
        """Send LLM output chunk"""
        return await self.send_json(session_id, {
            "type": "chunk",
            "content": chunk
        })

    async def send_action(
        self,
        session_id: str,
        action_type: str,
        content: str
    ) -> bool:
        """Notify client of detected action"""
        return await self.send_json(session_id, {
            "type": "action",
            "action_type": action_type,
            "content": content
        })

    async def send_execution_result(
        self,
        session_id: str,
        success: bool,
        output: str = "",
        error: str = ""
    ) -> bool:
        """Send command execution result"""
        return await self.send_json(session_id, {
            "type": "execution_result",
            "success": success,
            "output": output,
            "error": error
        })

    async def send_search_results(
        self,
        session_id: str,
        results: List[Dict[str, Any]]
    ) -> bool:
        """Send document search results"""
        return await self.send_json(session_id, {
            "type": "search_results",
            "results": results
        })

    async def send_error(self, session_id: str, message: str) -> bool:
        """Send error message"""
        return await self.send_json(session_id, {
            "type": "error",
            "message": message
        })

    async def send_complete(self, session_id: str) -> bool:
        """Signal that response is complete"""
        return await self.send_json(session_id, {
            "type": "complete"
        })

    async def send_stopped(self, session_id: str) -> bool:
        """Confirm that the response was stopped by the user"""
        return await self.send_json(session_id, {
            "type": "stopped"
        })

    async def send_status(self, session_id: str, status: str) -> bool:
        """Send status update"""
        return await self.send_json(session_id, {
            "type": "status",
            "status": status
        })

    async def broadcast_to_user(self, user_id: str, data: Dict[str, Any]):
        """Broadcast message to all sessions of a user"""
        if user_id not in self.user_sessions:
            return

        for session_id in self.user_sessions[user_id]:
            await self.send_json(session_id, data)

    def get_stats(self) -> Dict[str, Any]:
        """Get connection statistics"""
        return {
            "total_connections": len(self.active_connections),
            "total_users": len(self.user_sessions),
            "sessions": list(self.active_connections.keys())
        }


# Global connection manager instance
manager = ConnectionManager()
