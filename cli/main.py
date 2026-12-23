#!/usr/bin/env python3
"""GuatX-Code CLI - Interactive LLM-powered assistant"""

import os
import sys
import json
import argparse
import itertools
import urllib.request
import urllib.parse
from pathlib import Path
from typing import Optional, List, Dict
from datetime import datetime

# Rich for terminal UI
from rich.console import Console
from rich.panel import Panel
from rich.markdown import Markdown
from rich.syntax import Syntax
from rich.live import Live
from rich.spinner import Spinner
from rich.prompt import Prompt, Confirm
from rich.table import Table
from rich.markup import escape
from rich.text import Text

# Prompt toolkit for input
from prompt_toolkit import PromptSession
from prompt_toolkit.history import FileHistory

# Add parent to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent))

from backend.config import Config
from backend.core.llm import LLMConnector
from backend.core.executor import Executor, ExecutionResult
from backend.core.streaming_parser import StreamingParser, ActionType
from backend.core.permissions import PermissionManager

console = Console()

# System prompt for CLI mode
SYSTEM_PROMPT = """You are GuatX, an autonomous CLI agent. You ACT, you don't just explain.

CRITICAL: Always use commands (BASH:, WRITE_FILE:, READ_FILE:) - never just describe what you would do.

RULES:
1. If docker-compose.yml exists: ONLY use docker compose. NEVER run npm/pip/cargo directly.
2. When you find an error: FIX IT IMMEDIATELY with WRITE_FILE then rebuild.
3. Keep going until the task is DONE or impossible.
4. Minimal talking, maximum action.

Commands:
- BASH: <command>
- READ_FILE: <path>
- WRITE_FILE: <path>
  ```
  content here
  ```

Docker workflow:
1. BASH: docker compose up -d --build
2. BASH: docker compose logs
3. If error: READ_FILE, then WRITE_FILE fix, then rebuild

Working directory: {working_dir}"""

CHAT_SYSTEM_PROMPT = """You are GuatX, a helpful AI assistant. You can answer questions, help with coding, explain concepts, and have conversations.

You are in CHAT mode - you do NOT execute commands. Just have a helpful conversation.
"""


def web_search(query: str, num_results: int = 5) -> List[Dict]:
    """Search the web using DuckDuckGo HTML"""
    try:
        # Use DuckDuckGo HTML interface
        encoded_query = urllib.parse.quote_plus(query)
        url = f"https://html.duckduckgo.com/html/?q={encoded_query}"

        headers = {
            'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64; rv:120.0) Gecko/20100101 Firefox/120.0'
        }

        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=10) as response:
            html = response.read().decode('utf-8')

        # Simple parsing - extract results
        results = []
        import re

        # Find result blocks
        result_pattern = r'<a rel="nofollow" class="result__a" href="([^"]+)">([^<]+)</a>'
        snippet_pattern = r'<a class="result__snippet"[^>]*>([^<]+)</a>'

        links = re.findall(result_pattern, html)
        snippets = re.findall(snippet_pattern, html)

        for i, (link, title) in enumerate(links[:num_results]):
            snippet = snippets[i] if i < len(snippets) else ""
            # Decode DuckDuckGo redirect URL
            if 'uddg=' in link:
                try:
                    actual_url = urllib.parse.unquote(link.split('uddg=')[1].split('&')[0])
                except:
                    actual_url = link
            else:
                actual_url = link

            results.append({
                'title': title.strip(),
                'url': actual_url,
                'snippet': snippet.strip()
            })

        return results
    except Exception as e:
        console.print(f"[red]Web search error: {e}[/]")
        return []


class GuatXCLI:
    """Interactive CLI for GuatX"""

    def __init__(self, working_directory: Path = None, model: str = None):
        self.working_directory = working_directory or Path.cwd()
        self.config = Config

        # Override model if specified
        if model:
            self.config.LLM_MODEL = model

        # Initialize components
        self.permission_manager = PermissionManager(
            self.config,
            working_directory=self.working_directory
        )
        self.executor = Executor(self.permission_manager, self.working_directory)
        self.llm = LLMConnector(self.config)
        self.parser = StreamingParser()

        # Session state
        self.conversation_history: List[Dict[str, str]] = []
        self.max_history = 20
        self.chat_mode = False  # False = agent mode (executes), True = chat only
        self.private_mode = False  # Don't save history
        self.session_id = f"session_{int(datetime.now().timestamp())}"

        # Input history
        history_path = Path.home() / ".guatx" / "cli_history"
        history_path.parent.mkdir(parents=True, exist_ok=True)
        self.session = PromptSession(history=FileHistory(str(history_path)))

        # Session save path
        self.sessions_path = Path.home() / ".guatx" / "sessions"
        self.sessions_path.mkdir(parents=True, exist_ok=True)

    def show_banner(self):
        """Display welcome banner"""
        mode = "[green]Chat[/]" if self.chat_mode else "[cyan]Agent[/]"
        private = " [yellow](Private)[/]" if self.private_mode else ""
        banner = f"""[bold cyan]
   ___           _  __  __
  / _ \\_   _  __ _| |_\\ \\/ /
 | | | | | | |/ _` | __\\  /
 | |_| | |_| | (_| | |_ /  \\
  \\__\\_\\\\__,_|\\__,_|\\__/_/\\_\\
[/]
[dim]GuatX-Code CLI v{Config.VERSION}[/]
[dim]Working directory: {self.working_directory}[/]
[dim]LLM: {self.config.LLM_BACKEND} ({self.config.LLM_MODEL})[/]
[dim]Mode: {mode}{private}[/]

Type [cyan]/help[/] for commands, [cyan]/quit[/] to exit.
"""
        console.print(banner)

    def handle_command(self, cmd: str) -> bool:
        """Handle slash commands. Returns True to continue, False to exit."""
        parts = cmd.strip().split(maxsplit=1)
        command = parts[0].lower()
        args = parts[1] if len(parts) > 1 else ""

        if command in ["/quit", "/exit", "/q"]:
            if not self.private_mode and self.conversation_history:
                self.save_session()
            return False

        elif command == "/help":
            help_text = """
[bold]Session Commands:[/]
  /chat          Switch to chat mode (no command execution)
  /agent         Switch to agent mode (executes BASH/READ/WRITE)
  /private       Toggle private mode (don't save history)
  /clear         Clear conversation history
  /save          Save current session
  /load <id>     Load a saved session
  /sessions      List saved sessions

[bold]Web Search:[/]
  /websearch <query>   Search the web and show results
  /search <query>      Alias for /websearch

[bold]Documents (RAG):[/]
  /add-document <path>   Add a document to the knowledge base
  /documents             List indexed documents
  /search-docs <query>   Search in documents

[bold]System:[/]
  /models        List available models
  /model <name>  Switch to a different model
  /cd <path>     Change working directory
  /pwd           Show current directory
  /status        Show system status
  /quit, /exit   Exit the CLI
"""
            console.print(Panel(help_text, title="Help"))

        elif command == "/chat":
            self.chat_mode = True
            console.print("[green]Switched to Chat mode - no command execution[/]")

        elif command == "/agent":
            self.chat_mode = False
            console.print("[cyan]Switched to Agent mode - commands will be executed[/]")

        elif command == "/private":
            self.private_mode = not self.private_mode
            status = "[yellow]ON[/]" if self.private_mode else "[green]OFF[/]"
            console.print(f"[dim]Private mode: {status}[/]")

        elif command == "/clear":
            self.conversation_history.clear()
            console.print("[green]Conversation cleared[/]")

        elif command == "/save":
            self.save_session()
            console.print(f"[green]Session saved: {self.session_id}[/]")

        elif command == "/load":
            if not args:
                console.print("[yellow]Usage: /load <session_id>[/]")
            else:
                if self.load_session(args.strip()):
                    console.print(f"[green]Session loaded: {args}[/]")
                else:
                    console.print(f"[red]Session not found: {args}[/]")

        elif command == "/sessions":
            self.list_sessions()

        elif command in ["/websearch", "/search"]:
            if not args:
                console.print("[yellow]Usage: /websearch <query>[/]")
            else:
                self.do_web_search(args)

        elif command == "/add-document":
            if not args:
                console.print("[yellow]Usage: /add-document <file_path>[/]")
            else:
                self.add_document(args.strip())

        elif command == "/documents":
            self.list_documents()

        elif command == "/search-docs":
            if not args:
                console.print("[yellow]Usage: /search-docs <query>[/]")
            else:
                self.search_documents(args)

        elif command == "/models":
            models = self.llm.list_models()
            if models:
                console.print("[bold]Available models:[/]")
                for m in models:
                    marker = " [cyan](active)[/]" if m == self.config.LLM_MODEL else ""
                    console.print(f"  - {m}{marker}")
            else:
                console.print("[yellow]Could not list models[/]")

        elif command.startswith("/model"):
            if not args:
                console.print("[yellow]Usage: /model <name>[/]")
            else:
                self.llm.set_model(args.strip())
                self.config.LLM_MODEL = args.strip()
                console.print(f"[green]Switched to model: {args}[/]")

        elif command == "/cd":
            if not args:
                console.print("[yellow]Usage: /cd <path>[/]")
            else:
                result = self.executor.change_directory(args.strip())
                if result.success:
                    self.working_directory = self.executor.working_directory
                    self.permission_manager.set_working_directory(self.working_directory)
                    console.print(f"[green]Changed to: {self.working_directory}[/]")
                else:
                    console.print(f"[red]{escape(result.error)}[/]")

        elif command == "/pwd":
            console.print(f"[cyan]{self.working_directory}[/]")

        elif command == "/status":
            mode = "Chat" if self.chat_mode else "Agent"
            private = "Yes" if self.private_mode else "No"
            status = f"""
[bold]System Status[/]
  Working Dir: {self.working_directory}
  LLM Backend: {self.config.LLM_BACKEND}
  LLM Model: {self.config.LLM_MODEL}
  LLM Available: {self.llm.health_check()}
  Mode: {mode}
  Private: {private}
  History: {len(self.conversation_history)} messages
  Session: {self.session_id}
"""
            console.print(Panel(status, title="Status"))

        else:
            console.print(f"[yellow]Unknown command: {command}[/]")
            console.print("[dim]Type /help for available commands[/]")

        return True

    def do_web_search(self, query: str):
        """Perform web search and display results"""
        console.print(f"[dim]Searching: {query}[/]")

        results = web_search(query)

        if not results:
            console.print("[yellow]No results found[/]")
            return

        table = Table(title=f"Web Search: {query}")
        table.add_column("#", style="dim", width=3)
        table.add_column("Title", style="cyan", max_width=50)
        table.add_column("Snippet", max_width=60)

        for i, r in enumerate(results, 1):
            table.add_row(str(i), escape(r['title']), escape(r['snippet'][:100] + "..." if len(r.get('snippet', '')) > 100 else r.get('snippet', '')))

        console.print(table)

        # Ask if user wants to include in context
        if Confirm.ask("Include these results in conversation context?", default=True):
            context = f"Web search results for '{query}':\n\n"
            for r in results:
                context += f"- {r['title']}: {r['snippet']}\n  URL: {r['url']}\n\n"

            self.conversation_history.append({
                "role": "user",
                "content": f"[Web search results]\n{context}"
            })
            console.print("[green]Results added to context[/]")

    def add_document(self, file_path: str):
        """Add a document to the RAG knowledge base"""
        path = Path(file_path).expanduser().resolve()

        if not path.exists():
            console.print(f"[red]File not found: {path}[/]")
            return

        try:
            from backend.documents.indexer import DocumentIndexer
            from backend.documents.processor import DocumentProcessor

            indexer = DocumentIndexer(
                str(Config.FAISS_INDEX_PATH),
                Config.EMBEDDING_MODEL
            )

            processor = DocumentProcessor()
            text = processor.extract_text(path)

            if not text:
                console.print("[yellow]Could not extract text from document[/]")
                return

            # Index the document
            doc_id = f"doc_{int(datetime.now().timestamp())}"
            chunk_ids = indexer.index_document(doc_id, text, {
                "filename": path.name,
                "path": str(path),
                "user_id": "cli_user"
            })
            if not chunk_ids:
                console.print("[red]Document could not be indexed[/]")
                return

            console.print(f"[green]Document indexed: {path.name}[/]")
            console.print(f"[dim]Extracted {len(text)} characters[/]")

        except ImportError as e:
            console.print(f"[red]Document indexing not available: {e}[/]")
        except Exception as e:
            console.print(f"[red]Error indexing document: {e}[/]")

    def list_documents(self):
        """List indexed documents"""
        try:
            from backend.documents.indexer import DocumentIndexer

            indexer = DocumentIndexer(
                str(Config.FAISS_INDEX_PATH),
                Config.EMBEDDING_MODEL
            )

            # Get document count
            count = indexer.get_document_count()
            console.print(f"[dim]Indexed documents: {count}[/]")

        except Exception as e:
            console.print(f"[red]Error: {escape(str(e))}[/]")

    def search_documents(self, query: str):
        """Search in indexed documents"""
        try:
            from backend.documents.indexer import DocumentIndexer

            indexer = DocumentIndexer(
                str(Config.FAISS_INDEX_PATH),
                Config.EMBEDDING_MODEL
            )

            results = indexer.search(query, k=5)

            if not results:
                console.print("[yellow]No matching documents found[/]")
                return

            for i, r in enumerate(results, 1):
                console.print(Panel(
                    Text(r.get('content', '')[:500] + "..."),
                    title=f"[cyan]Result {i}[/] - {escape(r.get('metadata', {}).get('filename', 'Unknown'))}"
                ))

        except Exception as e:
            console.print(f"[red]Error: {escape(str(e))}[/]")

    def save_session(self):
        """Save current session to file"""
        if self.private_mode:
            return

        session_file = self.sessions_path / f"{self.session_id}.json"
        data = {
            "id": self.session_id,
            "created_at": datetime.now().isoformat(),
            "working_directory": str(self.working_directory),
            "chat_mode": self.chat_mode,
            "history": self.conversation_history
        }

        with open(session_file, 'w') as f:
            json.dump(data, f, indent=2)

    def load_session(self, session_id: str) -> bool:
        """Load a saved session"""
        session_file = self.sessions_path / f"{session_id}.json"

        if not session_file.exists():
            return False

        try:
            with open(session_file) as f:
                data = json.load(f)

            self.session_id = data.get("id", session_id)
            self.chat_mode = data.get("chat_mode", False)
            self.conversation_history = data.get("history", [])

            # Optionally change to saved working directory
            saved_dir = data.get("working_directory")
            if saved_dir and Path(saved_dir).exists():
                self.working_directory = Path(saved_dir)
                self.executor.change_directory(saved_dir)
                self.permission_manager.set_working_directory(self.working_directory)

            return True
        except Exception as e:
            console.print(f"[red]Error loading session: {e}[/]")
            return False

    def list_sessions(self):
        """List saved sessions"""
        sessions = list(self.sessions_path.glob("*.json"))

        if not sessions:
            console.print("[yellow]No saved sessions[/]")
            return

        table = Table(title="Saved Sessions")
        table.add_column("ID", style="cyan")
        table.add_column("Date", style="dim")
        table.add_column("Messages", justify="right")

        for session_file in sorted(sessions, reverse=True)[:10]:
            try:
                with open(session_file) as f:
                    data = json.load(f)
                table.add_row(
                    data.get("id", session_file.stem),
                    data.get("created_at", "Unknown")[:10],
                    str(len(data.get("history", [])))
                )
            except:
                pass

        console.print(table)

    def chat(self, user_input: str, auto_continue: bool = True) -> str:
        """Process user input and stream response"""
        # Build messages
        if self.chat_mode:
            system_prompt = CHAT_SYSTEM_PROMPT
        else:
            system_prompt = SYSTEM_PROMPT.format(working_dir=self.working_directory)

        messages = [{"role": "system", "content": system_prompt}]

        # Add history
        messages.extend(self.conversation_history[-self.max_history:])

        # Add user input
        messages.append({"role": "user", "content": user_input})
        self.conversation_history.append({"role": "user", "content": user_input})

        # In chat mode, just stream the response without execution
        if self.chat_mode:
            full_response = ""
            console.print()

            for chunk in self.llm.chat(messages, stream=True):
                full_response += chunk
                console.print(chunk, end="", markup=False)

            console.print()

            if full_response:
                self.conversation_history.append({"role": "assistant", "content": full_response})

            return full_response

        # Agent mode: Stream and execute
        max_iterations = 60
        iteration = 0
        full_response = ""

        while iteration < max_iterations:
            iteration += 1
            self.parser.reset()
            current_response = ""

            console.print()

            # The parser reads whole lines: a final newline completes the last one
            for chunk in itertools.chain(self.llm.chat(messages, stream=True), ["\n"]):
                current_response += chunk
                full_response += chunk

                # Print chunk
                console.print(chunk, end="", markup=False)

                # Check for actions
                text, action = self.parser.process_chunk(chunk)

                if action and action.is_valid():
                    console.print()  # Newline after action detection

                    if action.action_type == ActionType.BASH:
                        console.print(f"\n[bold yellow]Executing:[/] {escape(action.content)}")

                        result = self.executor.execute_bash(action.content)

                        if result.output:
                            console.print(Panel(
                                Text(result.output[:2000]),
                                title="[green]Output[/]" if result.success else "[red]Output[/]",
                                border_style="green" if result.success else "red"
                            ))

                        if result.error:
                            console.print(Panel(
                                Text(result.error),
                                title="[red]Error[/]",
                                border_style="red"
                            ))

                        # Continue conversation with result
                        if auto_continue:
                            output_msg = f"[OUTPUT]:\n{result.output}"
                            if result.error:
                                output_msg += f"\n[ERROR]:\n{result.error}"
                            output_msg += "\n\nContinue based on the output."

                            messages.append({"role": "assistant", "content": current_response})
                            messages.append({"role": "user", "content": output_msg})
                            break

                    elif action.action_type == ActionType.WRITE_FILE:
                        path = action.metadata.get("path", "")
                        console.print(f"\n[bold yellow]Writing file:[/] {escape(path)}")

                        result = self.executor.write_file(path, action.content)
                        if result.success:
                            console.print(f"[green]{escape(result.output)}[/]")
                        else:
                            console.print(f"[red]{escape(result.error)}[/]")

                        if auto_continue:
                            messages.append({"role": "assistant", "content": current_response})
                            messages.append({
                                "role": "user",
                                "content": f"File operation: {result.output or result.error}\nContinue."
                            })
                            break

                    elif action.action_type == ActionType.READ_FILE:
                        console.print(f"\n[bold yellow]Reading file:[/] {escape(action.content)}")

                        result = self.executor.read_file(action.content)
                        if result.success:
                            console.print(Panel(
                                Text(result.output[:2000]),
                                title=f"[cyan]{escape(action.content)}[/]"
                            ))
                        else:
                            console.print(f"[red]{escape(result.error)}[/]")

                        if auto_continue:
                            messages.append({"role": "assistant", "content": current_response})
                            file_content = result.output[:2000] if result.success else result.error
                            messages.append({
                                "role": "user",
                                "content": f"File content:\n{file_content}\nContinue."
                            })
                            break

            else:
                # No action in loop, check for incomplete actions via flush
                text, action = self.parser.flush()
                if action and action.is_valid():
                    if action.action_type == ActionType.WRITE_FILE:
                        path = action.metadata.get("path", "")
                        console.print(f"\n[bold yellow]Writing file (flushed):[/] {escape(path)}")
                        result = self.executor.write_file(path, action.content)
                        if result.success:
                            console.print(f"[green]{escape(result.output)}[/]")
                            if auto_continue:
                                messages.append({"role": "assistant", "content": current_response})
                                messages.append({"role": "user", "content": f"File written: {path}\nContinue."})
                                continue
                        else:
                            console.print(f"[red]{escape(result.error)}[/]")
                # Conversation complete
                console.print()
                break

        # Save to history
        if full_response.strip():
            self.conversation_history.append({"role": "assistant", "content": full_response})

        # Auto-save session
        if not self.private_mode:
            self.save_session()

        return full_response

    def run_interactive(self):
        """Run interactive mode"""
        self.show_banner()

        while True:
            try:
                mode_indicator = "[chat]" if self.chat_mode else "[agent]"
                private_indicator = " (private)" if self.private_mode else ""
                prompt_text = f"\n{mode_indicator}{private_indicator}> "

                user_input = self.session.prompt(prompt_text).strip()

                if not user_input:
                    continue

                if user_input.startswith("/"):
                    if not self.handle_command(user_input):
                        console.print("[yellow]Goodbye![/]")
                        break
                else:
                    self.chat(user_input)

            except KeyboardInterrupt:
                console.print("\n[yellow]Interrupted. Use /quit to exit[/]")
            except EOFError:
                break
            except Exception as e:
                console.print(f"[red]Error: {escape(str(e))}[/]")

    def run_single(self, instruction: str) -> bool:
        """Run a single instruction and exit. Returns True on success."""
        console.print(f"[dim]Working directory: {self.working_directory}[/]")
        console.print(f"[dim]Instruction: {escape(instruction)}[/]\n")

        try:
            response = self.chat(instruction)
            return True
        except Exception as e:
            console.print(f"[red]Error: {escape(str(e))}[/]")
            return False


def main():
    """CLI entry point"""
    parser = argparse.ArgumentParser(
        description="GuatX-Code CLI - LLM-powered system assistant",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  guatx-code                           # Interactive mode
  guatx-code -d /path/to/project       # Start in specific directory
  guatx-code -i "run docker compose"   # Execute single instruction
  guatx-code --chat                    # Start in chat mode (no execution)
  guatx-code --private                 # Private mode (no history saved)

Slash Commands:
  /help         Show all commands
  /chat         Switch to chat mode
  /agent        Switch to agent mode
  /websearch    Search the web
  /add-document Add a document to RAG
  /private      Toggle private mode
"""
    )

    parser.add_argument(
        "-d", "--directory",
        type=str,
        default=None,
        help="Working directory (default: current directory)"
    )

    parser.add_argument(
        "-i", "--instruction",
        type=str,
        default=None,
        help="Single instruction to execute (non-interactive mode)"
    )

    parser.add_argument(
        "-m", "--model",
        type=str,
        default=None,
        help="LLM model to use (default: from config)"
    )

    parser.add_argument(
        "--chat",
        action="store_true",
        help="Start in chat mode (no command execution)"
    )

    parser.add_argument(
        "--private",
        action="store_true",
        help="Private mode - don't save conversation history"
    )

    parser.add_argument(
        "--version",
        action="version",
        version=f"GuatX-Code {Config.VERSION}"
    )

    args = parser.parse_args()

    # Set working directory
    working_dir = Path(args.directory).resolve() if args.directory else Path.cwd()

    if not working_dir.exists():
        console.print(f"[red]Directory does not exist: {working_dir}[/]")
        sys.exit(1)

    if not working_dir.is_dir():
        console.print(f"[red]Not a directory: {working_dir}[/]")
        sys.exit(1)

    # Change to working directory
    os.chdir(working_dir)

    # Create CLI
    cli = GuatXCLI(working_directory=working_dir, model=args.model)

    # Apply flags
    if args.chat:
        cli.chat_mode = True
    if args.private:
        cli.private_mode = True

    # Run
    if args.instruction:
        # Single instruction mode
        success = cli.run_single(args.instruction)
        sys.exit(0 if success else 1)
    else:
        # Interactive mode
        cli.run_interactive()


if __name__ == "__main__":
    main()
