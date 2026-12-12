"""
Model Manager
- Tracks which model is currently loaded in Ollama
- Loads a model on demand, unloads previous one first
- Never loads two models at once (RAM protection)
- Streams generation token by token
"""

import os
import requests
import json
import time

OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")

# Best models per role, ordered by preference (will pick first available)
ROLE_MODELS = {
    "router":     ["qwen2.5:1.5b", "qwen2.5:3b", "llama3.2:1b"],
    "logic":      ["deepseek-r1:1.5b", "qwen2.5:1.5b", "llama3.2:3b"],
    "coder":      ["qwen2.5-coder:7b", "qwen2.5-coder:3b", "deepseek-coder:6.7b", "qwen2.5-coder:1.5b"],
    "researcher": ["qwen2.5:7b", "qwen2.5:3b", "llama3.2:3b"],
    "reviewer":   ["deepseek-r1:1.5b", "qwen2.5:3b", "llama3.2:3b"],
    "general":    ["qwen2.5:7b", "qwen2.5:3b", "llama3.2:3b", "qwen2.5:1.5b"],
}

# Cloud fallbacks if no local model available
CLOUD_MODELS = {
    "anthropic": {"env": "ANTHROPIC_API_KEY", "model": "claude-haiku-4-5-20251001"},
    "openai":    {"env": "OPENAI_API_KEY",     "model": "gpt-4o-mini"},
}


class ModelManager:
    def __init__(self):
        self._loaded_model = None
        self._available_local = []
        self._cloud_provider = None
        self._refresh_available()

    def _refresh_available(self):
        """Detect all locally installed models"""
        try:
            r = requests.get(f"{OLLAMA_URL}/api/tags", timeout=5)
            if r.status_code == 200:
                self._available_local = [m["name"] for m in r.json().get("models", [])]
                print(f"✅ Local models found: {self._available_local}")
                return
        except Exception:
            pass
        self._available_local = []

        # Check cloud fallbacks
        for provider, cfg in CLOUD_MODELS.items():
            if os.getenv(cfg["env"]):
                self._cloud_provider = provider
                print(f"✅ Cloud fallback: {provider}")
                return
        print("⚠️  No models found. Install Ollama + pull a model, or add API key to .env")

    def best_model_for_role(self, role: str) -> str | None:
        """Return best available model for a given agent role"""
        candidates = ROLE_MODELS.get(role, ROLE_MODELS["general"])
        for model in candidates:
            if model in self._available_local:
                return model
        # Any local model as last resort
        if self._available_local:
            return self._available_local[0]
        return None

    def list_available(self) -> list:
        self._refresh_available()
        result = [{"id": m, "name": m, "provider": "ollama", "type": "local"}
                  for m in self._available_local]
        for provider, cfg in CLOUD_MODELS.items():
            if os.getenv(cfg["env"]):
                result.append({"id": cfg["model"], "name": f"{provider}/{cfg['model']}",
                               "provider": provider, "type": "cloud"})
        return result

    def unload_current(self):
        """Unload whatever model is currently in RAM"""
        if self._loaded_model:
            try:
                requests.post(f"{OLLAMA_URL}/api/generate",
                    json={"model": self._loaded_model, "keep_alive": 0},
                    timeout=10)
                print(f"🗑️  Unloaded {self._loaded_model}")
            except Exception:
                pass
            self._loaded_model = None

    def generate(self, model: str, messages: list, role: str = "general"):
        """
        Generate response. Auto-detects provider.
        Yields chunks: {"type": "text"/"error", "content": str}
        """
        # Determine provider
        if model in self._available_local or model is None:
            # Use Ollama
            actual_model = model or self.best_model_for_role(role)
            if not actual_model:
                yield {"type": "error", "content": "No model available. Install Ollama and pull a model."}
                return
            # Unload previous model if different (RAM swap)
            if self._loaded_model and self._loaded_model != actual_model:
                self.unload_current()
            self._loaded_model = actual_model
            yield from self._ollama_generate(actual_model, messages)
        elif self._cloud_provider == "anthropic":
            yield from self._anthropic_generate(model, messages)
        elif self._cloud_provider == "openai":
            yield from self._openai_generate(model, messages)
        else:
            yield {"type": "error", "content": "No model available"}

    def _ollama_generate(self, model: str, messages: list):
        try:
            r = requests.post(
                f"{OLLAMA_URL}/api/chat",
                json={
                    "model": model,
                    "messages": messages,
                    "stream": True,
                    "options": {
                        "temperature": 0.2,
                        "num_predict": 4096,
                        "num_ctx": 8192,
                    },
                    "keep_alive": "10m",
                },
                stream=True,
                timeout=(30, None),
            )
            r.raise_for_status()
            for line in r.iter_lines():
                if line:
                    data = json.loads(line)
                    content = data.get("message", {}).get("content", "")
                    if content:
                        yield {"type": "text", "content": content}
                    if data.get("done"):
                        break
        except requests.exceptions.ConnectionError:
            yield {"type": "error", "content": "Cannot connect to Ollama. Run: ollama serve"}
        except Exception as e:
            yield {"type": "error", "content": f"Ollama error: {str(e)}"}

    def _anthropic_generate(self, model: str, messages: list):
        try:
            import anthropic
            client = anthropic.Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))
            system = next((m["content"] for m in messages if m["role"] == "system"), "")
            user_msgs = [m for m in messages if m["role"] != "system"]
            with client.messages.stream(
                model=CLOUD_MODELS["anthropic"]["model"],
                max_tokens=4096, system=system, messages=user_msgs
            ) as s:
                for text in s.text_stream:
                    yield {"type": "text", "content": text}
        except Exception as e:
            yield {"type": "error", "content": f"Anthropic error: {str(e)}"}

    def _openai_generate(self, model: str, messages: list):
        try:
            import openai
            client = openai.OpenAI(api_key=os.getenv("OPENAI_API_KEY"))
            for chunk in client.chat.completions.create(
                model=CLOUD_MODELS["openai"]["model"],
                messages=messages, stream=True
            ):
                content = chunk.choices[0].delta.content or ""
                if content:
                    yield {"type": "text", "content": content}
        except Exception as e:
            yield {"type": "error", "content": f"OpenAI error: {str(e)}"}
