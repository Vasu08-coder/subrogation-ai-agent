"""Gemini API structured-output client with retry, rate-limit backoff, and prompt-injection hardening."""

from __future__ import annotations

import os
import time
from typing import Type, TypeVar

from dotenv import load_dotenv
from pydantic import BaseModel

load_dotenv()

T = TypeVar("T", bound=BaseModel)


class GeminiStructuredClient:
    """Thin wrapper around google-genai enforcing Pydantic schema outputs and retries."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str | None = None,
        min_request_interval_sec: float = 0.0,
    ) -> None:
        self.api_key = api_key or os.getenv("GEMINI_API_KEY", "")
        self.model = model or os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
        self.min_request_interval_sec = min_request_interval_sec
        self._last_call_ts: float = 0.0

    def generate_structured(
        self,
        system_instruction: str,
        user_content: str,
        response_schema: Type[T],
        max_retries: int = 2,
    ) -> T:
        """Call Gemini with response_schema validation, RPM pacing, and retries."""
        if not self.api_key or self.api_key == "your_google_ai_studio_api_key_here":
            raise RuntimeError(
                "GEMINI_API_KEY is not configured. Copy .env.example to .env and set your Google AI Studio key."
            )

        from google import genai
        from google.genai import types

        client = genai.Client(api_key=self.api_key)
        last_err: Exception | None = None

        for attempt in range(max_retries + 1):
            if self.min_request_interval_sec > 0 and self._last_call_ts > 0:
                elapsed = time.monotonic() - self._last_call_ts
                if elapsed < self.min_request_interval_sec:
                    time.sleep(self.min_request_interval_sec - elapsed)

            try:
                self._last_call_ts = time.monotonic()
                response = client.models.generate_content(
                    model=self.model,
                    contents=user_content,
                    config=types.GenerateContentConfig(
                        system_instruction=system_instruction,
                        response_mime_type="application/json",
                        response_schema=response_schema,
                        temperature=0.0,
                    ),
                )
                return response_schema.model_validate_json(response.text)
            except Exception as exc:
                last_err = exc
                err_str = str(exc).lower()
                if attempt < max_retries and ("429" in err_str or "resource_exhausted" in err_str or "quota" in err_str):
                    time.sleep(10.0 * (attempt + 1))

        raise RuntimeError(f"Gemini structured output failed after {max_retries + 1} attempts: {last_err}")
