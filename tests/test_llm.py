"""llm.py + runlog.py tests. A fake client stands in for the API: no model is ever called."""

import asyncio
import dataclasses
import json

import pytest
from anthropic.types import Message, TextBlock, Usage
from pydantic import BaseModel, Field

import llm
import runlog


class Verdict(BaseModel):
    decision: str
    reasons: list[str] = Field(min_length=1)


def message(text: str, stop_reason: str = "end_turn", **usage) -> Message:
    return Message(
        id="msg_1",
        type="message",
        role="assistant",
        model="test-model",
        content=[TextBlock(type="text", text=text)],
        stop_reason=stop_reason,
        stop_sequence=None,
        usage=Usage(input_tokens=usage.get("input", 100), output_tokens=usage.get("output", 20),
                    cache_read_input_tokens=usage.get("cache_read", 0)),
    )


class FakeClient:
    def __init__(self, *responses: Message):
        self.responses = list(responses)
        self.requests: list[dict] = []
        self.messages = self

    async def create(self, **request):
        self.requests.append(request)
        return self.responses.pop(0)


@pytest.fixture
def fake(monkeypatch, tmp_path):
    """Install a fake client + a model id, and send run logs to tmp_path."""
    monkeypatch.setattr(llm, "settings", dataclasses.replace(llm.settings, model_id="test-model"))
    monkeypatch.setattr(runlog, "LOGS_DIR", tmp_path)

    def install(*responses: Message) -> FakeClient:
        client = FakeClient(*responses)
        monkeypatch.setattr(llm, "_client", client)
        return client

    return install


def log_lines(tmp_path, run_id="run1") -> list[dict]:
    return [json.loads(line) for line in (tmp_path / f"{run_id}.jsonl").read_text().splitlines()]


def ask(schema=Verdict):
    return asyncio.run(llm.complete_json(run_id="run1", agent="reviewer", system="sys", user="secret prompt", schema=schema))


def test_complete_json_returns_validated_model_and_logs_one_line(fake, tmp_path):
    client = fake(message('{"decision": "bid", "reasons": ["NAICS match"]}', cache_read=50))
    assert ask() == Verdict(decision="bid", reasons=["NAICS match"])

    request = client.requests[0]
    assert request["model"] == "test-model"
    assert request["output_config"]["format"]["type"] == "json_schema"

    [line] = log_lines(tmp_path)
    assert line["agent"] == "reviewer" and line["kind"] == "model" and line["tool"] == "test-model"
    assert (line["input_tokens"], line["output_tokens"], line["cache_hit"]) == (100, 20, True)
    assert "secret prompt" not in json.dumps(line)  # prompts are not logged


def test_invalid_json_is_retried_once_with_the_error(fake, tmp_path):
    client = fake(
        message('{"decision": "bid", "reasons": []}'),  # violates min_length=1
        message('{"decision": "bid", "reasons": ["fixed"]}'),
    )
    assert ask().reasons == ["fixed"]
    retry = client.requests[1]["messages"]
    assert retry[1]["role"] == "assistant"
    assert "failed validation" in retry[2]["content"] and "reasons" in retry[2]["content"]
    assert len(log_lines(tmp_path)) == 2


def test_two_invalid_answers_raise(fake):
    fake(message("not json"), message("still not json"))
    with pytest.raises(llm.LLMError, match="failed Verdict validation twice"):
        ask()


@pytest.mark.parametrize("stop_reason, msg", [("refusal", "model refused"), ("max_tokens", "cut off")])
def test_refusal_and_truncation_raise_and_are_logged(fake, tmp_path, stop_reason, msg):
    fake(message("", stop_reason=stop_reason))
    with pytest.raises(llm.LLMError, match=msg):
        ask()
    assert msg in log_lines(tmp_path)[0]["error"]


def test_missing_model_id_is_explained(fake, monkeypatch):
    fake()
    monkeypatch.setattr(llm, "settings", dataclasses.replace(llm.settings, model_id=None))
    with pytest.raises(llm.LLMError, match="MODEL_ID is not set"):
        ask()


def test_provider_config_errors_are_explained(monkeypatch):
    with pytest.raises(llm.LLMError, match="must be 'anthropic' or 'bedrock'"):
        llm.make_client("openai")
    monkeypatch.setattr(llm, "settings", dataclasses.replace(llm.settings, aws_region=None))
    with pytest.raises(llm.LLMError, match="AWS_REGION"):
        llm.make_client("bedrock")


def test_runlog_redacts_secrets(tmp_path, monkeypatch):
    monkeypatch.setattr(runlog, "LOGS_DIR", tmp_path)
    runlog.log_call(
        run_id="run1", agent="orchestrator", kind="tool", tool="search_opportunities", latency_ms=12.34,
        args={"naics": "541512", "api_key": "SECRET"}, cache_hit=True,
        error="GET https://api.sam.gov/x?api_key=SECRET&ncode=1 failed",
    )
    [line] = log_lines(tmp_path)
    assert "SECRET" not in json.dumps(line)
    assert line["args"] == {"naics": "541512", "api_key": "***"}
    assert line["latency_ms"] == 12.3


def test_run_ids_are_unique_and_sortable():
    a, b = runlog.new_run_id(), runlog.new_run_id()
    assert a != b and len(a) == len(b)
