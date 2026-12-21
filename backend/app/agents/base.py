"""Agent foundations: the LLM client abstraction and ``BaseAgent`` (blueprint 5, 14).

Every agent subclasses :class:`BaseAgent` and uses :meth:`BaseAgent.llm_structured`
for any model call. That helper enforces the hard rules in one place:

* PII is masked before the prompt leaves the process (rule 4).
* the model must return JSON matching a Pydantic schema; on failure it retries
  once with the validation error, then raises (rule 5).
* every call is written to the audit log with a prompt hash, masked input,
  output, token counts and cost (rule 3).

Three client implementations are provided: a real Anthropic client, a
``RecordedLLMClient`` that replays canned responses so the test suite runs with
no API key (rule in blueprint 14), and a ``NullLLMClient`` that refuses to be
called (used where a code path must stay deterministic).
"""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, TypeVar

from pydantic import BaseModel, ValidationError

from app.core.pii import PiiMasker, assert_clean
from app.core.schemas.agent import AgentContext, AgentResult

if TYPE_CHECKING:
    from app.core.audit import AuditLogger

TModel = TypeVar("TModel", bound=BaseModel)

# Rough per-million-token USD prices for cost logging only (not billing).
_PRICE_PER_MTOK = {
    "input": 3.0,
    "output": 15.0,
}


@dataclass
class LLMResponse:
    text: str
    model: str
    tokens_in: int = 0
    tokens_out: int = 0
    latency_ms: int = 0

    @property
    def cost_usd(self) -> float:
        return round(
            self.tokens_in / 1_000_000 * _PRICE_PER_MTOK["input"]
            + self.tokens_out / 1_000_000 * _PRICE_PER_MTOK["output"],
            6,
        )


class LLMClient(ABC):
    """Minimal async completion interface the agents depend on."""

    model: str

    @abstractmethod
    async def complete(
        self, system: str, user: str, *, temperature: float, max_tokens: int
    ) -> LLMResponse: ...


class AnthropicLLMClient(LLMClient):
    """Real client. Imports the SDK lazily so Phase-0 images need not ship it."""

    def __init__(self, api_key: str, model: str) -> None:
        self.model = model
        self._api_key = api_key
        self._client: Any = None

    def _ensure(self) -> Any:
        if self._client is None:
            from anthropic import AsyncAnthropic  # lazy

            self._client = AsyncAnthropic(api_key=self._api_key)
        return self._client

    async def complete(
        self, system: str, user: str, *, temperature: float, max_tokens: int
    ) -> LLMResponse:
        client = self._ensure()
        start = time.perf_counter()
        msg = await client.messages.create(
            model=self.model,
            system=system,
            max_tokens=max_tokens,
            temperature=temperature,
            messages=[{"role": "user", "content": user}],
        )
        latency = int((time.perf_counter() - start) * 1000)
        text = "".join(
            block.text for block in msg.content if getattr(block, "type", "") == "text"
        )
        usage = getattr(msg, "usage", None)
        return LLMResponse(
            text=text,
            model=self.model,
            tokens_in=getattr(usage, "input_tokens", 0) if usage else 0,
            tokens_out=getattr(usage, "output_tokens", 0) if usage else 0,
            latency_ms=latency,
        )


class RecordedLLMClient(LLMClient):
    """Replays canned responses in order (blueprint 14, VCR-style fixtures)."""

    def __init__(self, responses: list[str], model: str = "recorded") -> None:
        self.model = model
        self._responses = list(responses)
        self._i = 0
        self.calls: list[tuple[str, str]] = []

    async def complete(
        self, system: str, user: str, *, temperature: float, max_tokens: int
    ) -> LLMResponse:
        self.calls.append((system, user))
        if self._i >= len(self._responses):
            raise AssertionError("RecordedLLMClient ran out of canned responses")
        text = self._responses[self._i]
        self._i += 1
        return LLMResponse(text=text, model=self.model, tokens_in=0, tokens_out=0)


class NullLLMClient(LLMClient):
    model = "null"

    async def complete(
        self, system: str, user: str, *, temperature: float, max_tokens: int
    ) -> LLMResponse:
        raise RuntimeError(
            "NullLLMClient.complete called; this path must not hit the LLM"
        )


def _extract_json(text: str) -> str:
    """Pull a JSON object out of a model response (tolerates ```json fences)."""
    stripped = text.strip()
    if stripped.startswith("```"):
        stripped = stripped.strip("`")
        if stripped.lower().startswith("json"):
            stripped = stripped[4:]
        stripped = stripped.strip()
    start = stripped.find("{")
    end = stripped.rfind("}")
    if start != -1 and end != -1 and end > start:
        return stripped[start : end + 1]
    return stripped


@dataclass
class BaseAgent(ABC):
    """Common base. Subclasses implement :meth:`run` and return an AgentResult."""

    name: str = "agent"

    @abstractmethod
    async def run(self, ctx: AgentContext) -> AgentResult: ...

    async def llm_structured(
        self,
        ctx: AgentContext,
        *,
        system: str,
        user: str,
        schema: type[TModel],
        temperature: float = 0.0,
        max_tokens: int = 2000,
        ref_type: str | None = None,
        ref_id: Any | None = None,
    ) -> TModel:
        """Mask → call → validate (retry once) → audit. Returns the parsed model."""
        if ctx.llm is None:
            raise RuntimeError(f"{self.name}: no LLM client on context")
        masker = ctx.masker or PiiMasker()

        masked_user = masker.mask(user).text
        assert_clean(masked_user)  # defence in depth before anything leaves
        masked_system = masker.mask(system).text

        last_error: str | None = None
        attempt_user = masked_user
        for _attempt in range(2):
            response = await ctx.llm.complete(
                masked_system,
                attempt_user,
                temperature=temperature,
                max_tokens=max_tokens,
            )
            await self._audit(
                ctx, masked_system, attempt_user, response, ref_type, ref_id
            )
            try:
                parsed = schema.model_validate_json(_extract_json(response.text))
                return parsed
            except (ValidationError, ValueError) as exc:
                last_error = str(exc)
                attempt_user = (
                    f"{masked_user}\n\nYour previous reply was invalid: {last_error}\n"
                    "Return ONLY JSON matching the schema."
                )
        raise ValueError(f"{self.name}: LLM output failed validation twice: {last_error}")

    async def _audit(
        self,
        ctx: AgentContext,
        system: str,
        user: str,
        response: LLMResponse,
        ref_type: str | None,
        ref_id: Any | None,
    ) -> None:
        audit: AuditLogger | None = ctx.audit
        if audit is None:
            return
        await audit.log_llm_call(
            tenant_id=ctx.tenant_id,
            actor=f"agent:{self.name}",
            system=system,
            user=user,
            response=response,
            ref_type=ref_type,
            ref_id=ref_id,
        )


__all__ = [
    "AgentContext",
    "AgentResult",
    "AnthropicLLMClient",
    "BaseAgent",
    "LLMClient",
    "LLMResponse",
    "NullLLMClient",
    "RecordedLLMClient",
]
