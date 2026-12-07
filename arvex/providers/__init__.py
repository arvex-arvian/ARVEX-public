"""Brain providers (#167): one small interface for every brain that can write a text reply.

`Provider.stream(system, messages)` yields the reply as text pieces; `complete()` returns it whole. Messages are
plain `{"role": "user" | "assistant", "content": str}` turns. A provider says what it is through `kind`:

- `claude`: the Claude API (`ClaudeProvider`). Live chat with tools still goes through `arvex/brain/`.
- `local`: a model on this PC (Ollama, llama.cpp, LM Studio). Nothing leaves the PC.
- `free_cloud`: a free online tier (Groq, Gemini). Treated as sharing data, so `private_ok` is False: private
  turns (memory, notes, email, screen) never go there unless `ARVEX_PRIVATE_TO_FREE_CLOUD` is on.

Local servers and free tiers mostly speak the OpenAI chat API, so `OpenAICompatProvider` covers them with one
class; `backup_from_env()` builds the one ARVEX falls back to (see `docs/design/hybrid-brain.md`).
"""

from .base import CLAUDE, FREE_CLOUD, KINDS, LOCAL, Provider, ProviderError
from .claude import ClaudeProvider
from .openai_compat import OpenAICompatProvider, backup_from_env

__all__ = ["CLAUDE", "FREE_CLOUD", "KINDS", "LOCAL", "ClaudeProvider", "OpenAICompatProvider", "Provider",
           "ProviderError", "backup_from_env"]
