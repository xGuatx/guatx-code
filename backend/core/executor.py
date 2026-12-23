"""Command and file operations executor"""

import os
import signal
import subprocess
import time
from pathlib import Path
from typing import Dict, Any, Optional
from dataclasses import dataclass
import logging

from ..config import Config

logger = logging.getLogger(__name__)


@dataclass
class ExecutionResult:
    """Result of command or file operation execution"""
    success: bool
    output: str = ""
    error: str = ""
    metadata: Optional[Dict[str, Any]] = None

    def __post_init__(self):
        if self.metadata is None:
            self.metadata = {}

    def to_dict(self) -> dict:
        return {
            "success": self.success,
            "output": self.output,
            "error": self.error,
            "metadata": self.metadata
        }


class Executor:
    """Executes bash commands and file operations"""

    DEFAULT_TIMEOUT = Config.COMMAND_TIMEOUT
    MAX_OUTPUT_LINES = Config.MAX_OUTPUT_LINES
    MAX_OUTPUT_CHARS = Config.MAX_OUTPUT_CHARS

    def __init__(self, permission_manager=None, working_directory: Path = None, new_session: bool = False):
        self.permission_manager = permission_manager
        self.working_directory = working_directory or Path.cwd()
        # True for the WebUI: lets stop() end the command with all its children.
        # False for the CLI, where commands need the terminal (Ctrl+C, sudo prompt).
        self.new_session = new_session
        self.process: Optional[subprocess.Popen] = None

    def stop(self):
        """Kill the running command, if any"""
        process = self.process
        if process is None or process.poll() is not None:
            return
        if self.new_session:
            os.killpg(process.pid, signal.SIGKILL)
        else:
            process.kill()

    def _resolve(self, path: str) -> Path:
        """Relative paths start from the working directory"""
        return Path(self.working_directory) / Path(path).expanduser()

    def execute_bash(self, command: str) -> ExecutionResult:
        """Execute a bash command"""
        # Check permission if manager exists
        if self.permission_manager:
            if not self.permission_manager.check_bash_permission(command):
                return ExecutionResult(
                    success=False,
                    error="Permission denied by user"
                )

        start_time = time.time()

        try:
            process = subprocess.Popen(
                command,
                shell=True,
                cwd=self.working_directory,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                errors="replace",
                start_new_session=self.new_session
            )
            self.process = process

            try:
                stdout, stderr = process.communicate(timeout=self.DEFAULT_TIMEOUT)
                execution_time = time.time() - start_time

                return ExecutionResult(
                    success=process.returncode == 0,
                    output=self._truncate_output(stdout),
                    error=self._truncate_output(stderr),
                    metadata={
                        "return_code": process.returncode,
                        "execution_time": execution_time
                    }
                )

            except subprocess.TimeoutExpired:
                self.stop()
                try:
                    stdout, stderr = process.communicate(timeout=5)
                except Exception:
                    stdout, stderr = "", ""

                timeout_msg = f"[TIMEOUT after {self.DEFAULT_TIMEOUT}s - command killed]"

                return ExecutionResult(
                    success=False,
                    output=self._truncate_output(stdout) if stdout else "",
                    error=f"{self._truncate_output(stderr)}\n{timeout_msg}" if stderr else timeout_msg,
                    metadata={"timed_out": True}
                )

        except Exception as e:
            logger.error(f"Command execution error: {e}")
            return ExecutionResult(
                success=False,
                error=f"Execution error: {str(e)}"
            )

    def _truncate_output(self, output: str) -> str:
        """Truncate output to prevent memory issues"""
        if not output:
            return output

        if len(output) > self.MAX_OUTPUT_CHARS:
            output = output[:self.MAX_OUTPUT_CHARS] + f"\n... [truncated, {len(output) - self.MAX_OUTPUT_CHARS} chars omitted]"

        lines = output.split('\n')
        if len(lines) > self.MAX_OUTPUT_LINES:
            output = '\n'.join(lines[:self.MAX_OUTPUT_LINES]) + f"\n... [truncated, {len(lines) - self.MAX_OUTPUT_LINES} lines omitted]"

        return output

    def read_file(self, path: str) -> ExecutionResult:
        """Read a file"""
        file_path = self._resolve(path)

        if self.permission_manager:
            if not self.permission_manager.check_file_permission("read", str(file_path)):
                return ExecutionResult(success=False, error="Permission denied")

        try:
            if not file_path.exists():
                return ExecutionResult(success=False, error=f"File does not exist: {path}")

            if not file_path.is_file():
                return ExecutionResult(success=False, error=f"Not a file: {path}")

            content = file_path.read_text()

            return ExecutionResult(
                success=True,
                output=content,
                metadata={"path": str(file_path.absolute())}
            )

        except Exception as e:
            return ExecutionResult(success=False, error=f"Error reading file: {str(e)}")

    def write_file(self, path: str, content: str) -> ExecutionResult:
        """Write content to a file"""
        file_path = self._resolve(path)

        if self.permission_manager:
            if not self.permission_manager.check_file_permission("write", str(file_path)):
                return ExecutionResult(success=False, error="Permission denied")

        try:
            file_path.parent.mkdir(parents=True, exist_ok=True)
            file_path.write_text(content)

            logger.info(f"File written: {path}")

            return ExecutionResult(
                success=True,
                output=f"File written successfully: {path}",
                metadata={"path": str(file_path.absolute())}
            )

        except Exception as e:
            return ExecutionResult(success=False, error=f"Error writing file: {str(e)}")

    def delete_file(self, path: str) -> ExecutionResult:
        """Delete a file"""
        file_path = self._resolve(path)

        if self.permission_manager:
            if not self.permission_manager.check_file_permission("delete", str(file_path)):
                return ExecutionResult(success=False, error="Permission denied")

        try:
            if not file_path.exists():
                return ExecutionResult(success=False, error=f"File does not exist: {path}")

            file_path.unlink()

            logger.info(f"File deleted: {path}")

            return ExecutionResult(
                success=True,
                output=f"File deleted successfully: {path}"
            )

        except Exception as e:
            return ExecutionResult(success=False, error=f"Error deleting file: {str(e)}")

    def list_directory(self, path: str = ".") -> ExecutionResult:
        """List directory contents"""
        dir_path = self._resolve(path)

        try:
            if not dir_path.exists():
                return ExecutionResult(success=False, error=f"Directory does not exist: {path}")

            if not dir_path.is_dir():
                return ExecutionResult(success=False, error=f"Not a directory: {path}")

            items = []
            for item in sorted(dir_path.iterdir()):
                item_type = "DIR" if item.is_dir() else "FILE"
                items.append(f"{item_type:6} {item.name}")

            output = "\n".join(items)

            return ExecutionResult(success=True, output=output)

        except Exception as e:
            return ExecutionResult(success=False, error=f"Error listing directory: {str(e)}")

    def change_directory(self, path: str) -> ExecutionResult:
        """Change working directory"""
        dir_path = self._resolve(path).resolve()

        try:
            if not dir_path.exists():
                return ExecutionResult(success=False, error=f"Directory does not exist: {path}")

            if not dir_path.is_dir():
                return ExecutionResult(success=False, error=f"Not a directory: {path}")

            self.working_directory = dir_path
            os.chdir(dir_path)

            logger.info(f"Changed directory to: {dir_path}")

            return ExecutionResult(
                success=True,
                output=f"Changed to: {dir_path}"
            )

        except Exception as e:
            return ExecutionResult(success=False, error=f"Error changing directory: {str(e)}")
