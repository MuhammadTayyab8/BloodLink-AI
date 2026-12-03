"""FallbackLlm: one ADK model that tries several LLM providers in order.

Free API keys run out after a few calls, so every agent uses this model:
    Gemini -> (other Gemini model) -> Groq -> OpenRouter -> ...
If a provider fails (rate limit, quota, network, bad tool-calling), it is put
on a short cooldown and the next one is tried with the same request.
The name of the provider that answered is attached to the response so the
AI Activity page can show it.
"""
import time
from typing import AsyncGenerator

from pydantic import PrivateAttr
from google.adk.models.base_llm import BaseLlm
from google.adk.models.lite_llm import LiteLlm
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse

from app.config import LLM_PROVIDERS

RATE_LIMIT_COOLDOWN = 120   # seconds to skip a provider after a 429 / quota error
ERROR_COOLDOWN = 30         # seconds to skip a provider after any other error


class AllProvidersFailed(RuntimeError):
    pass


class _Provider:
    def __init__(self, cfg: dict):
        self.model = cfg["model"]
        self.vision = bool(cfg.get("vision", False))
        extra = {"api_key": cfg.get("api_key"), "num_retries": 0, "timeout": 45}
        if cfg.get("base_url"):
            extra["api_base"] = cfg["base_url"]
        self.llm = LiteLlm(model=self.model, **{k: v for k, v in extra.items() if v is not None})
        self.blocked_until = 0.0

    def available(self) -> bool:
        return time.time() >= self.blocked_until

    def block(self, error: Exception) -> None:
        text = str(error).lower()
        rate_limited = any(w in text for w in ("429", "rate", "quota", "exhausted", "limit"))
        self.blocked_until = time.time() + (RATE_LIMIT_COOLDOWN if rate_limited else ERROR_COOLDOWN)


def _has_image(llm_request: LlmRequest) -> bool:
    for content in llm_request.contents or []:
        for part in content.parts or []:
            if part.inline_data and (part.inline_data.mime_type or "").startswith("image/"):
                return True
    return False


class FallbackLlm(BaseLlm):
    model: str = "fallback-chain"
    _providers: list = PrivateAttr(default_factory=list)

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._providers = [_Provider(cfg) for cfg in LLM_PROVIDERS]

    async def generate_content_async(
        self, llm_request: LlmRequest, stream: bool = False
    ) -> AsyncGenerator[LlmResponse, None]:
        needs_vision = _has_image(llm_request)
        errors = []

        for provider in self._providers:
            if not provider.available():
                errors.append(f"{provider.model}: cooling down")
                continue
            if needs_vision and not provider.vision:
                continue

            # Each attempt gets its own copy (LiteLlm mutates the request).
            request = llm_request.model_copy(deep=True)
            request.model = provider.model
            try:
                responses = [r async for r in provider.llm.generate_content_async(request, stream=False)]
            except Exception as e:  # rate limit, auth, network, unsupported tools...
                provider.block(e)
                errors.append(f"{provider.model}: {str(e)[:150]}")
                print(f"[llm] {provider.model} failed, trying next provider: {str(e)[:150]}")
                continue

            if not responses or all(r.content is None for r in responses):
                provider.block(RuntimeError("empty response"))
                errors.append(f"{provider.model}: empty response")
                continue

            for r in responses:
                r.custom_metadata = {**(r.custom_metadata or {}), "provider": provider.model}
                yield r
            return

        raise AllProvidersFailed("All LLM providers failed: " + " | ".join(errors or ["none configured"]))


MODEL = FallbackLlm()
