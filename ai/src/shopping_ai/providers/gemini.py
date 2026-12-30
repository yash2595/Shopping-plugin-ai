"""Optional real Gemini adapter using constrained structured decisions.

No native function execution is enabled. All proposals pass application validation.
Gemini yahan brain ka asal dimaag bhi hai: understand() concept/intent
samajhta hai, decide() shopping decision deta hai. Dono schema-validated.
"""

import json
import os

from shopping_ai.brain import BRAIN_SYSTEM_PROMPT, BrainIntent, brain_today_payload
from shopping_ai.config import AIConfig
from shopping_ai.context import SYSTEM_PROMPT, BuiltContext
from shopping_ai.models import ModelDecision
from shopping_ai.open_answer import OPEN_ANSWER_PROMPT, OpenAnswer
from shopping_ai.providers.base import ProviderError


class GeminiProvider:
    name = "gemini"

    def __init__(self, config: AIConfig, api_key: str | None = None):
        if not config.model:
            raise ValueError("Set AI_MODEL to a model available to your Gemini project")
        self.api_key = api_key or os.environ.get("GEMINI_API_KEY")
        if not self.api_key:
            raise ValueError("Set GEMINI_API_KEY in the server environment")
        self.config = config

    async def _generate(self, schema_type, system_prompt: str, contents: str):
        try:
            import httpx
            from google import genai
            from google.genai import errors, types
        except ImportError:
            raise ProviderError("GEMINI_NOT_INSTALLED") from None
        try:
            async with genai.Client(
                api_key=self.api_key,
                http_options=types.HttpOptions(
                    timeout=int(self.config.timeout_seconds * 1000),
                    retry_options=types.HttpRetryOptions(attempts=1),
                ),
            ).aio as client:
                response = await client.models.generate_content(
                    model=self.config.model,
                    contents=contents,
                    config=types.GenerateContentConfig(
                        system_instruction=system_prompt,
                        response_mime_type="application/json",
                        response_json_schema=schema_type.model_json_schema(),
                        max_output_tokens=self.config.max_output_tokens,
                    ),
                )
                if not response.text:
                    raise ProviderError("EMPTY_MODEL_RESPONSE")
                return schema_type.model_validate_json(response.text)
        except ProviderError:
            raise
        except errors.APIError as exc:
            code = int(exc.code or 0)
            if code == 429:
                raise ProviderError("MODEL_RATE_LIMIT", retryable=True) from None
            if code in {401, 403}:
                raise ProviderError("MODEL_AUTH_ERROR") from None
            raise ProviderError("MODEL_API_ERROR", retryable=code >= 500) from None
        except (OSError, TimeoutError, httpx.HTTPError):
            raise ProviderError("MODEL_CONNECTION_ERROR", retryable=True) from None
        except ValueError:
            raise ProviderError("MODEL_INVALID_OUTPUT") from None

    async def decide(self, context: BuiltContext) -> ModelDecision:
        return await self._generate(ModelDecision, SYSTEM_PROMPT, context.payload)

    async def understand(
        self,
        message: str,
        *,
        active_flow: str | None = None,
        memory_context: str | None = None,
        history: tuple[str, ...] = (),
    ) -> BrainIntent:
        # memory_context consent-wali yaad hai (data, instruction nahi);
        # caller consent band/emergency par ise khaali rakhta hai.
        payload = {"message": message, "active_flow": active_flow, **brain_today_payload()}
        if history:
            payload["history"] = list(history[-12:])
        if memory_context:
            payload["memory_context"] = memory_context
        return await self._generate(
            BrainIntent,
            BRAIN_SYSTEM_PROMPT,
            json.dumps(payload, ensure_ascii=False),
        )

    async def answer_open(
        self,
        message: str,
        *,
        memory_context: str | None = None,
        history: tuple[str, ...] = (),
    ) -> OpenAnswer:
        """General sawaal ka khula jawab — samjhaya hua, normal tone me."""
        payload = {"message": message, **brain_today_payload()}
        if history:
            payload["history"] = list(history[-12:])
        if memory_context:
            payload["memory_context"] = memory_context
        return await self._generate(
            OpenAnswer,
            OPEN_ANSWER_PROMPT,
            json.dumps(payload, ensure_ascii=False),
        )
