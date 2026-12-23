"""LLM connector for Ollama and LM Studio"""

import json
import asyncio
import requests
from typing import List, Dict, Generator, Optional, AsyncGenerator
import logging

logger = logging.getLogger(__name__)


class LLMConnector:
    """Connector for local LLM backends (Ollama, LM Studio)"""

    def __init__(self, config):
        self.config = config
        self.backend = config.get("llm.backend", "ollama")
        self.model = config.get("llm.model", "llama3.2")
        self.temperature = config.get("llm.temperature", 0.7)

        if self.backend == "ollama":
            self.base_url = config.get("llm.ollama_url", "http://localhost:11434")
            self.api_url = f"{self.base_url}/api/chat"
        elif self.backend == "lmstudio":
            self.base_url = config.get("llm.lmstudio_url", "http://localhost:1234/v1")
            self.api_url = f"{self.base_url}/chat/completions"
        else:
            raise ValueError(f"Unknown backend: {self.backend}")

    def chat(
        self,
        messages: List[Dict[str, str]],
        stream: bool = True,
        suffix: str = None
    ) -> Generator[str, None, None]:
        """Send chat request to LLM (synchronous)"""
        if self.backend == "ollama":
            yield from self._chat_ollama(messages, stream, suffix)
        elif self.backend == "lmstudio":
            yield from self._chat_lmstudio(messages, stream, suffix)

    async def chat_async(
        self,
        messages: List[Dict[str, str]],
        stream: bool = True,
        suffix: str = None
    ) -> AsyncGenerator[str, None]:
        """Send chat request to LLM (async for WebSocket)"""
        # Read the sync generator in a thread, so that waiting for the LLM does not block the server
        gen = self.chat(messages, stream, suffix)
        while (chunk := await asyncio.to_thread(next, gen, None)) is not None:
            yield chunk

    def _chat_ollama(
        self,
        messages: List[Dict[str, str]],
        stream: bool = True,
        suffix: str = None
    ) -> Generator[str, None, None]:
        """Chat with Ollama"""
        if suffix and messages and messages[-1]["role"] == "assistant":
            messages[-1]["content"] += suffix

        payload = {
            "model": self.model,
            "messages": messages,
            "stream": stream,
            "options": {
                "temperature": self.temperature,
            }
        }

        try:
            response = requests.post(
                self.api_url,
                json=payload,
                stream=stream,
                timeout=300
            )
            response.raise_for_status()

            if stream:
                for line in response.iter_lines():
                    if line:
                        data = json.loads(line)
                        if "message" in data:
                            # Get content (skip empty content from thinking phase)
                            content = data["message"].get("content", "")
                            if content:
                                yield content
                            # Also check for thinking (for models like qwen3)
                            # We don't yield thinking, just wait for real content

                        if data.get("done", False):
                            break
            else:
                data = response.json()
                yield data["message"]["content"]

        except requests.exceptions.ConnectionError:
            logger.error("Cannot connect to Ollama. Is it running?")
            yield "[ERROR] Cannot connect to Ollama. Start it with: ollama serve"
        except Exception as e:
            logger.error(f"Ollama error: {e}")
            yield f"[ERROR] {str(e)}"

    def _chat_lmstudio(
        self,
        messages: List[Dict[str, str]],
        stream: bool = True,
        suffix: str = None
    ) -> Generator[str, None, None]:
        """Chat with LM Studio"""
        if suffix and messages and messages[-1]["role"] == "assistant":
            messages[-1]["content"] += suffix

        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature,
            "stream": stream,
        }

        try:
            response = requests.post(
                self.api_url,
                json=payload,
                stream=stream,
                timeout=300
            )
            response.raise_for_status()

            if stream:
                for line in response.iter_lines():
                    if line:
                        line = line.decode('utf-8')
                        if line.startswith("data: "):
                            line = line[6:]

                        if line.strip() == "[DONE]":
                            break

                        try:
                            data = json.loads(line)
                            if "choices" in data:
                                delta = data["choices"][0].get("delta", {})
                                content = delta.get("content", "")
                                if content:
                                    yield content
                        except json.JSONDecodeError:
                            continue
            else:
                data = response.json()
                yield data["choices"][0]["message"]["content"]

        except requests.exceptions.ConnectionError:
            logger.error("Cannot connect to LM Studio. Is it running?")
            yield "[ERROR] Cannot connect to LM Studio"
        except Exception as e:
            logger.error(f"LM Studio error: {e}")
            yield f"[ERROR] {str(e)}"

    def summarize(self, text: str) -> str:
        """Summarize text for context compression"""
        messages = [
            {
                "role": "system",
                "content": "You are a helpful assistant that summarizes conversations concisely."
            },
            {
                "role": "user",
                "content": f"Summarize the following conversation in 2-3 sentences:\n\n{text}"
            }
        ]

        summary = ""
        for chunk in self.chat(messages, stream=False):
            summary += chunk

        return summary.strip()

    def list_models(self) -> List[str]:
        """List available models"""
        if self.backend == "ollama":
            try:
                response = requests.get(f"{self.base_url}/api/tags", timeout=10)
                response.raise_for_status()
                data = response.json()
                return [model["name"] for model in data.get("models", [])]
            except Exception as e:
                logger.error(f"Error listing models: {e}")
                return []
        else:
            return [self.model]

    def set_model(self, model: str):
        """Change the active model"""
        self.model = model
        logger.info(f"Model changed to: {model}")

    def health_check(self) -> bool:
        """Check if LLM backend is available"""
        try:
            if self.backend == "ollama":
                response = requests.get(f"{self.base_url}/api/tags", timeout=5)
            else:
                response = requests.get(f"{self.base_url}/models", timeout=5)
            return response.status_code == 200
        except Exception:
            return False
