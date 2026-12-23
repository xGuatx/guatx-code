# GuatX-Code

A unified CLI and WebUI tool for LLM-powered system administration and development tasks.

## Features

- **Dual Interface**: Use via command line (CLI) or web browser (WebUI)
- **Chat Mode**: Conversational AI assistant without command execution
- **Workspace Mode**: Execute bash commands, read/write files with AI assistance
- **Document RAG**: Upload documents (PDF, TXT, MD, DOCX) for context-aware responses
- **Model Selection**: Switch between available Ollama models
- **Session Management**: Save, load, and manage conversation history
- **Web Search**: Optional DuckDuckGo integration for current information

## Installation

Requires Python 3.10+ and [Ollama](https://ollama.ai/) running locally.

```bash
# Install with pipx (recommended)
pipx install /path/to/guatx-code

# Or with pip
pip install /path/to/guatx-code

# With PDF and DOCX support
pipx install "/path/to/guatx-code[docs-extended]"
```

## Usage

### WebUI Server

```bash
# Start server on default port 8000
guatx-code-server

# Custom port and host
guatx-code-server -p 8083 -H 0.0.0.0

# Options:
#   -p, --port    Port to listen on (default: 8000)
#   -H, --host    Host to bind (default: 127.0.0.1, use 0.0.0.0 for external access)
#   --reload      Enable auto-reload for development
```

Default credentials: `admin@guatx.local` / `changeme`

### CLI

```bash
# Start interactive CLI
guatx-code

# CLI Commands:
#   /chat         Switch to chat mode (no execution)
#   /agent        Switch to agent mode (with execution)
#   /websearch    Toggle web search
#   /private      Toggle private mode (no history saving)
#   /add-document Add a document for RAG context
#   /sessions     List saved sessions
#   /save         Save current session
#   /load         Load a saved session
#   /model        Change LLM model
#   /help         Show all commands
#   /quit         Exit
```

## Session Types

### Chat Mode
- Conversational assistant only
- No command execution
- Safe for general questions and discussions

### Workspace Mode
- Full command execution capabilities
- Specify a working directory for file operations
- AI can run bash commands, read/write files
- Commands execute from the specified workspace path

## Configuration

Environment variables (or `.env` file):

```bash
# LLM Configuration
LLM_BACKEND=ollama              # ollama or lmstudio
LLM_MODEL=llama3.2              # Model name (auto-detects if not set)
OLLAMA_URL=http://localhost:11434

# Authentication
SECRET_KEY=your-secret-key      # Change in production
ADMIN_EMAIL=admin@guatx.local
ADMIN_PASSWORD=changeme

# Database
DATABASE_URL=sqlite:///data/guatx.db
```

## Architecture

```
guatx-code/
|---- backend/
|   |---- main.py              # FastAPI server
|   |---- auth.py              # JWT authentication
|   |---- database.py          # SQLAlchemy models
|   |---- config.py            # Configuration
|   |---- routers/             # API endpoints
|   |---- core/                # LLM, executor, parser
|   |---- documents/           # RAG indexing
|   \---- websocket/           # Real-time chat
|---- cli/
|   \---- main.py              # CLI interface
\---- frontend/
    \---- src/                 # React WebUI
```

## Requirements

- Python 3.10+
- Ollama (or LM Studio) running locally
- Node.js (for frontend development only)

## Development

```bash
# Clone and install dependencies
git clone <repo>
cd guatx-code

# Build frontend
./build.sh

# Install in development mode
pip install -e .

# Run server with auto-reload
guatx-code-server --reload
```

## License

MIT
