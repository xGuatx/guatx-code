"""Streaming parser for detecting and executing actions in LLM output"""

import re
from typing import Optional, Tuple, Dict, Any
from enum import Enum
from dataclasses import dataclass


class ActionType(Enum):
    """Types of actions that can be detected"""
    BASH = "BASH"
    WRITE_FILE = "WRITE_FILE"
    READ_FILE = "READ_FILE"


@dataclass
class ParsedAction:
    """Represents a parsed action ready for execution"""
    action_type: ActionType
    content: str
    metadata: Optional[Dict[str, Any]] = None

    def __post_init__(self):
        if self.metadata is None:
            self.metadata = {}

    def __repr__(self):
        return f"ParsedAction({self.action_type.value}, content_len={len(self.content)})"

    def is_valid(self) -> bool:
        """Check if action is valid and safe to execute"""
        if not self.content or len(self.content.strip()) < 2:
            return False

        # Block dangerous commands for BASH
        if self.action_type == ActionType.BASH:
            dangerous = ['rm -rf /', 'rm -rf /*', 'mkfs', 'dd if=', ':(){', '> /dev/sda']
            for d in dangerous:
                if d in self.content:
                    return False

            # Block commands that reference thinking tokens (model artifacts)
            thinking_patterns = ['/think', '<think>', '</think>', '/thought', '<thought>']
            for pattern in thinking_patterns:
                if pattern in self.content.lower():
                    return False

        return True

    def to_dict(self) -> dict:
        return {
            "action_type": self.action_type.value,
            "content": self.content,
            "metadata": self.metadata
        }


class StreamingParser:
    """
    Parser that detects commands in streaming LLM output.
    Supports BASH, WRITE_FILE, and READ_FILE actions.
    """

    def __init__(self):
        self.buffer = ""
        self.in_heredoc = False
        self.heredoc_delimiter = None
        self.heredoc_content = []
        self.heredoc_command = ""
        self.in_code_block = False
        self.code_block_content = []
        self.pending_write_path = None

    def process_chunk(self, chunk: str) -> Tuple[str, Optional[ParsedAction]]:
        """
        Process a chunk of streaming text.
        Returns (text_to_display, action_to_execute)
        """
        self.buffer += chunk

        # Handle heredoc mode
        if self.in_heredoc:
            return self._handle_heredoc()

        # Handle code block for WRITE_FILE
        if self.in_code_block:
            return self._handle_code_block()

        # Only process complete lines
        if '\n' not in self.buffer:
            return "", None

        lines = self.buffer.split('\n')
        self.buffer = lines[-1]
        complete_lines = lines[:-1]

        text_to_display = ""

        for i, line in enumerate(complete_lines):
            stripped = line.strip()

            # Check for BASH command
            bash_match = re.match(r'^BASH:\s*(.+)$', stripped)
            if bash_match:
                command = bash_match.group(1).strip()

                # Check for heredoc start
                heredoc_match = re.search(r"(?<!<)<<-?\s*['\"]?([A-Za-z_]\w*)['\"]?(?=\s|$|[>|;&)])", command)
                if heredoc_match:
                    self.in_heredoc = True
                    self.heredoc_delimiter = heredoc_match.group(1)
                    self.heredoc_command = command
                    self.heredoc_content = []
                    # The chunk may already hold the following lines
                    self.buffer = '\n'.join(complete_lines[i + 1:] + [self.buffer])
                    return text_to_display, self._handle_heredoc()[1]

                # Regular command
                action = ParsedAction(ActionType.BASH, command)
                return text_to_display, action

            # Check for WRITE_FILE - FIXED PATTERN
            write_match = re.match(r'^WRITE_FILE:\s*([^\n]+)$', stripped)
            if write_match:
                self.pending_write_path = write_match.group(1).strip()
                continue

            # Check for code block start after WRITE_FILE
            if self.pending_write_path and stripped.startswith("```"):
                self.in_code_block = True
                self.code_block_content = []
                self.buffer = '\n'.join(complete_lines[i + 1:] + [self.buffer])
                return text_to_display, self._handle_code_block()[1]

            # Check for READ_FILE
            read_match = re.match(r'^READ_FILE:\s*(.+)$', stripped)
            if read_match:
                path = read_match.group(1).strip()
                action = ParsedAction(ActionType.READ_FILE, path)
                return text_to_display, action

            # Not a command, display as text
            text_to_display += line + "\n"

        return text_to_display, None

    def _handle_heredoc(self) -> Tuple[str, Optional[ParsedAction]]:
        """Handle heredoc content accumulation"""
        if '\n' not in self.buffer:
            return "", None

        lines = self.buffer.split('\n')
        self.buffer = lines[-1]
        complete_lines = lines[:-1]

        for line in complete_lines:
            if line.strip() == self.heredoc_delimiter:
                # Build full command with heredoc content
                full_command = self.heredoc_command + "\n"
                full_command += "\n".join(self.heredoc_content)
                full_command += "\n" + self.heredoc_delimiter

                # Reset heredoc state
                self.in_heredoc = False
                self.heredoc_delimiter = None
                self.heredoc_content = []
                self.heredoc_command = ""

                action = ParsedAction(ActionType.BASH, full_command)
                return "", action
            else:
                self.heredoc_content.append(line)

        return "", None

    def _handle_code_block(self) -> Tuple[str, Optional[ParsedAction]]:
        """Handle code block content for WRITE_FILE"""
        if '\n' not in self.buffer:
            return "", None

        lines = self.buffer.split('\n')
        self.buffer = lines[-1]
        complete_lines = lines[:-1]

        for line in complete_lines:
            if line.strip() == "```":
                # End of code block
                content = "\n".join(self.code_block_content)
                path = self.pending_write_path

                # Reset state
                self.in_code_block = False
                self.code_block_content = []
                self.pending_write_path = None

                action = ParsedAction(
                    ActionType.WRITE_FILE,
                    content,
                    metadata={"path": path}
                )
                return "", action
            else:
                self.code_block_content.append(line)

        return "", None

    def flush(self) -> Tuple[str, Optional[ParsedAction]]:
        """Flush remaining buffer - handle incomplete blocks"""
        # Handle incomplete code block (model stopped mid-generation)
        if self.in_code_block and self.pending_write_path and self.code_block_content:
            content = "\n".join(self.code_block_content)
            path = self.pending_write_path

            # Reset state
            self.in_code_block = False
            self.code_block_content = []
            self.pending_write_path = None
            self.buffer = ""

            return "", ParsedAction(
                ActionType.WRITE_FILE,
                content,
                metadata={"path": path}
            )

        if not self.buffer:
            return "", None

        # Check for BASH command in remaining buffer
        match = re.match(r'^BASH:\s*(.+)$', self.buffer.strip())
        if match:
            command = match.group(1).strip()
            self.buffer = ""
            return "", ParsedAction(ActionType.BASH, command)

        remaining = self.buffer
        self.buffer = ""
        return remaining, None

    def reset(self):
        """Reset parser state"""
        self.buffer = ""
        self.in_heredoc = False
        self.heredoc_delimiter = None
        self.heredoc_content = []
        self.heredoc_command = ""
        self.in_code_block = False
        self.code_block_content = []
        self.pending_write_path = None
