"""Permission management for GuatX-Code"""

from enum import Enum
from typing import Dict, List, Callable, Optional
from pathlib import Path
import logging

logger = logging.getLogger(__name__)

# Critical paths that should NEVER be modified
PROTECTED_PATHS = [
    "/",
    "/bin",
    "/boot",
    "/dev",
    "/etc",
    "/home",
    "/lib",
    "/lib64",
    "/opt",
    "/proc",
    "/root",
    "/run",
    "/sbin",
    "/srv",
    "/sys",
    "/tmp",
    "/usr",
    "/var",
]

# Dangerous command patterns
BLACKLISTED_PATTERNS = [
    "rm -rf /",
    "rm -rf /*",
    "rm -fr /",
    "rm -fr /*",
    "> /dev/sda",
    "mkfs.",
    "dd if=",
    ":(){:|:&};:",  # Fork bomb
    # Dangerous Docker commands
    "docker system prune -a -f",
    "docker volume prune -f",
    "docker rm -f $(docker ps",
    "docker rmi -f $(docker images",
    "docker stop $(docker ps",
]


class PermissionMode(Enum):
    """Permission modes"""
    ALWAYS = "always"      # Always allow
    SESSION = "session"    # Allow for this session
    ASK = "ask"           # Ask every time
    NEVER = "never"       # Never allow


class PermissionManager:
    """Manages permissions for commands and file operations"""

    def __init__(
        self,
        config=None,
        working_directory: Path = None,
        permission_callback: Optional[Callable[[str, str], bool]] = None
    ):
        """
        Initialize permission manager.

        Args:
            config: Configuration object
            working_directory: Working directory for auto-approval
            permission_callback: Async callback for asking permission (for WebUI)
                                 Signature: async (operation, details) -> bool
        """
        self.config = config
        self.session_permissions: Dict[str, bool] = {}
        self.working_directory = working_directory
        self.permission_callback = permission_callback
        self.auto_approve_in_working_dir = True

    def is_protected_path(self, path: str) -> bool:
        """Check if path is a protected system path"""
        try:
            resolved = str(Path(path).resolve())
            if resolved in PROTECTED_PATHS:
                return True
            for protected in PROTECTED_PATHS:
                if resolved == protected or (
                    resolved.startswith(protected + "/") and
                    resolved.count("/") <= protected.count("/") + 1
                ):
                    if protected == "/" or resolved == protected:
                        return True
            return False
        except Exception:
            return True

    def is_blacklisted(self, command: str) -> bool:
        """Check if command is blacklisted"""
        for pattern in BLACKLISTED_PATTERNS:
            if pattern in command:
                logger.warning(f"Blacklisted command detected: {pattern}")
                return True
        return False

    def check_bash_permission(self, command: str) -> bool:
        """Check if bash command execution is allowed"""
        # Check blacklist first
        if self.is_blacklisted(command):
            logger.warning(f"Command blocked (blacklisted): {command}")
            return False

        # Auto-approve if in working directory context
        if self.auto_approve_in_working_dir and self.working_directory:
            logger.debug(f"Auto-approved (project directory): {command}")
            return True

        # Check session permission
        if command in self.session_permissions:
            return self.session_permissions[command]

        # For WebUI, use callback if available
        if self.permission_callback:
            # Return True by default for WebUI (permissions handled differently)
            return True

        # Default: allow (CLI will handle its own prompts)
        return True

    def check_file_permission(self, operation: str, path: str) -> bool:
        """Check if file operation is allowed"""
        # CRITICAL: Check protected paths first
        if self.is_protected_path(path):
            logger.error(f"BLOCKED: Cannot {operation} protected system path: {path}")
            return False

        # Auto-approve if in working directory
        if self.auto_approve_in_working_dir and self.working_directory:
            try:
                import os
                file_abs = os.path.abspath(path)
                working_abs = os.path.abspath(self.working_directory)
                if file_abs.startswith(working_abs):
                    logger.debug(f"Auto-approved (project file): {path}")
                    return True
            except Exception:
                pass

        # Check session permission
        permission_key = f"{operation}:{path}"
        if permission_key in self.session_permissions:
            return self.session_permissions[permission_key]

        # For WebUI, use callback if available
        if self.permission_callback:
            return True

        return True

    def grant_session_permission(self, key: str):
        """Grant permission for the current session"""
        self.session_permissions[key] = True
        logger.info(f"Session permission granted: {key}")

    def revoke_session_permission(self, key: str):
        """Revoke a session permission"""
        if key in self.session_permissions:
            del self.session_permissions[key]
            logger.info(f"Session permission revoked: {key}")

    def clear_session_permissions(self):
        """Clear all session-specific permissions"""
        self.session_permissions.clear()
        logger.info("All session permissions cleared")

    def set_working_directory(self, path: Path):
        """Update the working directory"""
        self.working_directory = path
        logger.info(f"Working directory set to: {path}")
