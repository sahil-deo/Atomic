"""Providers turn the neutral message shape into each API's and stream back text and tool calls (no network: recorded streams)."""
from __future__ import annotations

import json

import httpx

from atomic.agent.providers import make_provider

HISTORY = [
    {"role": "system", "content": "be brief"},
    {"role": "user", "content": "add milk"},
    {"role": "assistant", "content": "", "tool_calls": [{"id": "call_1", "name": "todo_add", "arguments": {"text": "milk"}}]},
    {"role": "tool", "tool_call_id": "call_1", "name": "todo_add", "content": '{"ok":true}'},
    {"role": "user", "content": "and list them"},
]
TOOLS = [{"name": "todo_list", "description": "List.", "parameters": {"type": "object", "properties": {"all": {"type": "boolean"}}, "required": []}}]


def _client(body: str, seen: list):
    def handler(req: httpx.Request):
        seen.append(json.loads(req.content))
        return httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def _collect(p):
    out = []
    async for c in p.stream(HISTORY, TOOLS):
        out.append(c)
    return out


def _sse(*events):
    return "".join(f"data: {json.dumps(e) if not isinstance(e, str) else e}\n\n" for e in events)


async def test_openai_compatible_streams_text_and_assembles_tool_call_pieces():
    seen = []
    body = _sse({"choices": [{"delta": {"content": "Sure"}}]},
                {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "a", "function": {"name": "todo_", "arguments": '{"al'}}]}}]},
                {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"name": "list", "arguments": 'l": true}'}}]}, "finish_reason": "tool_calls"}]},
                "[DONE]")
    p = make_provider({"provider": "openai", "model": "m", "endpoint": "http://x/v1"}, http=_client(body, seen), secret="k")
    chunks = await _collect(p)
    assert chunks[0] == {"content": "Sure"}
    assert chunks[1] == {"tool_calls": [{"name": "todo_list", "arguments": {"all": True}}]}
    sent = seen[0]
    assert sent["messages"][2]["tool_calls"][0]["function"] == {"name": "todo_add", "arguments": '{"text": "milk"}'}
    assert sent["messages"][3] == {"role": "tool", "tool_call_id": "call_1", "content": '{"ok":true}'}
    assert sent["tools"][0]["type"] == "function"


async def test_anthropic_gets_system_separately_and_tool_results_as_user_blocks():
    seen = []
    body = ("event: content_block_start\ndata: " + json.dumps({"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}}) + "\n\n"
            "event: content_block_delta\ndata: " + json.dumps({"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "Here"}}) + "\n\n"
            "event: content_block_start\ndata: " + json.dumps({"type": "content_block_start", "index": 1, "content_block": {"type": "tool_use", "id": "t", "name": "todo_list", "input": {}}}) + "\n\n"
            "event: content_block_delta\ndata: " + json.dumps({"type": "content_block_delta", "index": 1, "delta": {"type": "input_json_delta", "partial_json": '{"all": false}'}}) + "\n\n"
            "event: message_delta\ndata: " + json.dumps({"type": "message_delta", "delta": {"stop_reason": "tool_use"}, "usage": {}}) + "\n\n")
    p = make_provider({"provider": "anthropic", "model": "claude"}, http=_client(body, seen), secret="k")
    chunks = await _collect(p)
    assert chunks[0] == {"content": "Here"} and chunks[1] == {"tool_calls": [{"name": "todo_list", "arguments": {"all": False}}]}
    sent = seen[0]
    assert sent["system"] == "be brief"
    assert sent["messages"][1]["content"][0] == {"type": "tool_use", "id": "call_1", "name": "todo_add", "input": {"text": "milk"}}
    assert sent["messages"][2]["content"][0]["type"] == "tool_result"
    assert sent["tools"][0]["input_schema"]["properties"]["all"] == {"type": "boolean"}


async def test_gemini_uses_function_calls_and_responses():
    seen = []
    body = _sse({"candidates": [{"content": {"parts": [{"text": "Ok"}, {"functionCall": {"name": "todo_list", "args": {"all": True}}}]},
                                 "finishReason": "STOP"}]})
    p = make_provider({"provider": "gemini", "model": "gemini-x"}, http=_client(body, seen), secret="k")
    chunks = await _collect(p)
    assert chunks[:2] == [{"content": "Ok"}, {"tool_calls": [{"name": "todo_list", "arguments": {"all": True}}]}]
    sent = seen[0]
    assert sent["systemInstruction"]["parts"][0]["text"] == "be brief"
    assert sent["contents"][1] == {"role": "model", "parts": [{"functionCall": {"name": "todo_add", "args": {"text": "milk"}}}]}
    assert sent["contents"][2]["parts"][0]["functionResponse"]["name"] == "todo_add"


async def test_a_refused_key_is_a_plain_message():
    from atomic.agent.providers import ProviderError
    client = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(401, json={"error": {"message": "bad key"}})))
    p = make_provider({"provider": "openai", "model": "m"}, http=client, secret="k")
    try:
        await _collect(p)
    except ProviderError as e:
        assert "refused the API key" in str(e)
    else:
        raise AssertionError("expected a ProviderError")


async def test_profile_overrides_flow_to_providers():
    seen = []
    body = _sse({"choices": [{"delta": {"content": "Hi"}, "finish_reason": "stop"}]}, "[DONE]")
    p = make_provider({"provider": "openai", "model": "m", "profile": "small",
                       "overrides": {"temperature": 0.75, "reply_tokens": 512, "max_tools": 4}},
                      http=_client(body, seen), secret="k")
    await _collect(p)
    assert seen[0]["temperature"] == 0.75 and seen[0]["max_tokens"] == 512 and p.profile["max_tools"] == 4


async def test_ollama_think_and_flags_flow_to_chat_body():
    seen = []
    body = json.dumps({"message": {"content": "Ok"}, "done": True}) + "\n"
    p = make_provider(
        {"provider": "ollama", "model": "qwen3.5:4b", "flags": "--thinking=false --keep-alive=10m --seed=42"},
        http=_client(body, seen),
    )
    chunks = await _collect(p)
    assert chunks[0]["content"] == "Ok"
    sent = seen[0]
    assert sent["think"] is False
    assert sent["keep_alive"] == "10m"
    assert sent["options"]["seed"] == 42

    seen2 = []
    p2 = make_provider(
        {"provider": "ollama", "model": "qwen3.5:4b", "flags": "--no-think --num-gpu=1"},
        http=_client(body, seen2),
    )
    await _collect(p2)
    assert seen2[0]["think"] is False
    assert seen2[0]["options"]["num_gpu"] == 1


async def test_gemini_returns_the_thought_signature_with_the_call():
    seen = []
    body = _sse({"candidates": [{"content": {"parts": [{"functionCall": {"name": "todo_list", "args": {}}, "thoughtSignature": "sig"}]}}]})
    p = make_provider({"provider": "gemini", "model": "models/gemini-3-flash"}, http=_client(body, seen), secret="k")
    assert (await _collect(p))[0]["tool_calls"][0]["extra"] == {"thoughtSignature": "sig"}
    call = {"id": "c", "name": "todo_list", "arguments": {}}
    for extra, sent in (({"extra": {"thoughtSignature": "sig"}}, "sig"), ({}, "skip_thought_signature_validator")):
        _, out = p._convert([{"role": "assistant", "content": "", "tool_calls": [{**call, **extra}]}])
        assert out[0]["parts"][0]["thoughtSignature"] == sent
    assert p.model == "gemini-3-flash"


def test_gemini_schema_inlines_refs_and_drops_what_gemini_refuses():
    from atomic.agent.providers.cloud import _gemini_schema
    out = _gemini_schema({"type": "object", "$defs": {"V": {"type": "string", "format": "uri"}},
                          "properties": {"a": {"$ref": "#/$defs/V"}, "b": {"anyOf": [{"type": "integer"}, {"type": "null"}]},
                                         "c": {"type": ["string", "null"]}}})
    assert out["properties"] == {"a": {"type": "string"}, "b": {"type": "integer", "nullable": True},
                                 "c": {"type": "string", "nullable": True}}


async def test_health_says_when_the_server_lacks_the_model():
    client = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"data": [{"id": "a"}]})))
    assert (await make_provider({"provider": "openai", "model": "a"}, http=client).health())["ok"]
    assert "no model called b" in (await make_provider({"provider": "openai", "model": "b"}, http=client).health())["error"]


async def test_list_models_keeps_only_chat_models():
    def handler(req: httpx.Request):
        if "generativelanguage" in req.url.host:
            return httpx.Response(200, json={"models": [{"name": "models/gemini-a", "supportedGenerationMethods": ["generateContent"]},
                                                        {"name": "models/other", "supportedGenerationMethods": ["embedContent"]}]})
        return httpx.Response(200, json={"data": [{"id": "llama"}, {"id": "whisper-large"}]})
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    assert await make_provider({"provider": "openai", "model": ""}, http=client).list_models() == ["llama"]
    assert await make_provider({"provider": "gemini", "model": ""}, http=client).list_models() == ["gemini-a"]


async def test_an_unreachable_model_falls_back_and_stays_there(srv):
    from conftest import FakeProvider
    from atomic.agent.providers import ProviderError

    class Down(FakeProvider):
        tries = 0

        async def stream(self, messages, tools=None, options=None):
            Down.tries += 1
            raise ProviderError("Cannot reach it.")
            yield {}

    down, up = Down([]), FakeProvider(["hi", "again"])
    srv.settings.set({"a": {"provider": "openai", "model": "a"}, "b": {"provider": "openai", "model": "b"}}, "models", "saved")
    srv.settings.set(["a", "gone", "b"], "models", "fallbacks")
    srv.runs.provider = lambda mid: {"a": down, "b": up}[mid]
    switched = []
    p = srv.runs.provider_with_fallbacks("a", on_switch=lambda *x: switched.append(x[:2]))
    for _ in range(2):
        assert [c async for c in p.stream([])][0]["content"]
    assert switched == [("a", "b")] and Down.tries == 1


def test_fallbacks_keep_local_only_data_local(srv):
    srv.settings.set({"here": {"provider": "ollama", "model": "x"}, "also": {"provider": "ollama", "model": "y"},
                      "cloud": {"provider": "anthropic", "model": "z"}}, "models", "saved")
    srv.settings.set(["cloud", "also"], "models", "fallbacks")
    srv.settings.set([], "local_only_apps")
    assert srv.runs.fallbacks("here") == ["cloud", "also"]
    srv.settings.set(["gmail"], "local_only_apps")
    assert srv.runs.fallbacks("here") == ["also"]


def test_health_and_conversation_fallbacks_reach_the_chat(srv):
    from starlette.testclient import TestClient

    from atomic.server import create_app

    class Health:
        def __init__(self, ok):
            self.ok = ok

        async def health(self):
            return {"ok": self.ok}

    srv.settings.set({"a": {"provider": "ollama", "model": "a"}, "b": {"provider": "ollama", "model": "b"}}, "models", "saved")
    srv.settings.set("a", "models", "default")
    srv.settings.set(["b"], "models", "fallbacks")
    srv.runs.provider = lambda mid: Health(mid == "b")
    client = TestClient(create_app(srv), base_url="http://127.0.0.1")
    assert client.get("/api/models/health").json() == {"a": {"ok": False}, "b": {"ok": True}}
    cid = srv.db.create_conversation("t")["id"]
    assert client.get(f"/api/conversations/{cid}").json()["fallbacks"] == ["b"]
