"""LLM package — public API.

The only symbol callers outside this package should import is ``call_llm``.
The provider SDK (httpx calls to the OpenAI-compatible endpoint) lives
exclusively in ``app.llm.client`` and is never imported by any other module.
"""

from app.llm.client import call_llm

__all__ = ["call_llm"]
