"""The ONLY module that calls a model. Providers: Anthropic API, Bedrock.

Model IDs come from config (settings.model_id), never hardcoded.

Two entry points, both async so research workers can run in parallel:
  - complete(...)       one Messages API call (used by agent loops with tools)
  - complete_json(...)  one call whose answer must validate against a Pydantic model;
                        on a validation failure it retries ONCE with the error, then gives up
Every call writes one line to the run log (runlog.py).
"""

import time
from typing import Any, TypeVar

import anthropic
from anthropic.types import Message
from pydantic import BaseModel, ValidationError

import runlog
from config import settings

T = TypeVar("T", bound=BaseModel)

MAX_TOKENS = 16000

_client: Any = None  # created on first use; tests replace it with a fake


class LLMError(RuntimeError):
    """The model call could not produce a usable answer. The message says why."""


def make_client(provider: str | None = None) -> Any:
    provider = provider or settings.llm_provider
    if provider == "anthropic":
        return anthropic.AsyncAnthropic()  # reads ANTHROPIC_API_KEY
    if provider == "bedrock":
        if not settings.aws_region:
            raise LLMError("LLM_PROVIDER=bedrock needs AWS_REGION in .env")
        return anthropic.AsyncAnthropicBedrockMantle(aws_region=settings.aws_region)  # AWS credentials chain
    raise LLMError(f"LLM_PROVIDER must be 'anthropic' or 'bedrock'; got {provider!r}")


def _get_client() -> Any:
    global _client
    if _client is None:
        _client = make_client()
    return _client


def _model_id() -> str:
    if not settings.model_id:
        raise LLMError("MODEL_ID is not set in .env (e.g. claude-sonnet-5-5, or a Bedrock model ID)")
    return settings.model_id


async def complete(
    *,
    run_id: str,
    agent: str,
    system: str,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
    output_config: dict[str, Any] | None = None,
    max_tokens: int = MAX_TOKENS,
) -> Message:
    """One model call. Raises LLMError on a refusal or a truncated answer."""
    request: dict[str, Any] = {
        "model": _model_id(),
        "max_tokens": max_tokens,
        "system": system,
        "messages": messages,
    }
    if tools:
        request["tools"] = tools
    if output_config:
        request["output_config"] = output_config

    start = time.perf_counter()
    error = None
    response = None
    try:
        response = await _get_client().messages.create(**request)
        if response.stop_reason == "refusal":
            category = getattr(response.stop_details, "category", None)
            error = f"model refused (category: {category})"
        elif response.stop_reason == "max_tokens":
            error = f"answer was cut off at max_tokens={max_tokens}"
    except anthropic.APIError as e:
        error = f"{type(e).__name__}: {e}"
        raise LLMError(f"{agent}: model call failed: {error}") from e
    finally:
        usage = response.usage if response is not None else None
        runlog.log_call(
            run_id=run_id,
            agent=agent,
            kind="model",
            tool=request["model"],
            latency_ms=(time.perf_counter() - start) * 1000,
            cache_hit=bool(usage.cache_read_input_tokens) if usage else None,
            input_tokens=usage.input_tokens if usage else None,
            output_tokens=usage.output_tokens if usage else None,
            error=error,
        )
    if error:
        raise LLMError(f"{agent}: {error}")
    return response


def _text(response: Message) -> str:
    return "".join(b.text for b in response.content if b.type == "text")


async def complete_json(*, run_id: str, agent: str, system: str, user: str, schema: type[T]) -> T:
    """Ask for JSON matching `schema` (structured outputs), validate it with Pydantic,
    and retry once with the validation error if it does not validate.
    """
    output_config = {"format": {"type": "json_schema", "schema": anthropic.transform_schema(schema)}}
    messages: list[dict[str, Any]] = [{"role": "user", "content": user}]

    for attempt in (1, 2):
        response = await complete(
            run_id=run_id, agent=agent, system=system, messages=messages, output_config=output_config
        )
        text = _text(response)
        try:
            return schema.model_validate_json(text)
        except ValidationError as e:
            if attempt == 2:
                raise LLMError(f"{agent}: output failed {schema.__name__} validation twice: {e}") from e
            messages += [
                {"role": "assistant", "content": response.content},  # unchanged, thinking blocks included
                {
                    "role": "user",
                    "content": f"That JSON failed validation:\n{e}\nReturn corrected JSON only.",
                },
            ]
    raise AssertionError("unreachable")


if __name__ == "__main__":
    # Smoke test with your real key/model (one small, cheap call): uv run python -m llm
    import asyncio

    class Ping(BaseModel):
        ok: bool

    run_id = runlog.new_run_id()
    answer = asyncio.run(
        complete_json(run_id=run_id, agent="smoke", system="Answer in JSON.", user="Reply with ok=true.", schema=Ping)
    )
    print(answer, f"(log: {runlog.LOGS_DIR / (run_id + '.jsonl')})")
