"""The language-model client (Ollama, OpenAI-compatible, Azure) and the assistant's tools (no network, no database)."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app.assistant import llm
from app.assistant.llm import LlmError, make_chat
from app.assistant.tools import TOOL_SPECS, TOOLS, run_tool
from app.core.config import Settings

REPLY = {"model": "gpt-4o", "choices": [{"message": {"role": "assistant", "content": "Hi"}, "finish_reason": "stop"}],
         "usage": {"prompt_tokens": 12, "completion_tokens": 3}}


@pytest.fixture()
def server():
    """A local stand-in for the model server; `script` holds the (status, body) to send next."""
    script, seen = [], []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):   # Ollama's model list
            data = json.dumps({"models": [{"name": "qwen2.5:7b"}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            seen.append({"path": self.path, "key": self.headers.get("api-key"),
                         "auth": self.headers.get("Authorization"),
                         "body": json.loads(self.rfile.read(int(self.headers["Content-Length"])))})
            status, body = script.pop(0) if script else (200, REPLY)
            data = json.dumps(body).encode()
            self.send_response(status)
            if status == 429:
                self.send_header("Retry-After", "0")
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}", script, seen
    srv.shutdown()


def settings(endpoint: str, key: str = "k") -> Settings:
    return Settings(llm_provider="azure", azure_openai_endpoint=endpoint, azure_openai_api_key=key,
                    azure_openai_deployment="gpt 4o", azure_openai_timeout_s=5)


def ollama(url: str, **over) -> Settings:
    return Settings(**{"llm_provider": "ollama", "llm_base_url": url, "llm_model": "qwen2.5:7b", "llm_timeout_s": 5,
                       **over})


def test_ollama_request_shape(server):
    url, _, seen = server
    reply = make_chat(ollama(url))([{"role": "user", "content": "hi"}], TOOL_SPECS)
    assert reply.message["content"] == "Hi"
    req = seen[0]
    assert req["path"] == "/v1/chat/completions" and req["auth"] is None and req["key"] is None
    assert req["body"]["model"] == "qwen2.5:7b" and req["body"]["temperature"] == 0.2
    assert req["body"]["tool_choice"] == "auto" and len(req["body"]["tools"]) == len(TOOLS)


def test_openai_compatible_sends_its_key_and_accepts_a_v1_base(server):
    url, _, seen = server
    make_chat(Settings(llm_provider="openai", llm_base_url=f"{url}/v1", llm_model="m", llm_api_key="sk-x",
                       llm_temperature=None))([{"role": "user", "content": "hi"}], None)
    assert seen[0]["path"] == "/v1/chat/completions" and seen[0]["auth"] == "Bearer sk-x"
    assert "temperature" not in seen[0]["body"] and "tools" not in seen[0]["body"]


def test_tool_arguments_sent_as_an_object_are_normalized(server):
    url, script, _ = server
    call = {"id": "c1", "type": "function", "function": {"name": "term_trends", "arguments": {"a": 1}}}
    script.append((200, {"choices": [{"message": {"role": "assistant", "content": None, "tool_calls": [call]},
                                      "finish_reason": "tool_calls"}]}))
    reply = make_chat(ollama(url))([{"role": "user", "content": "hi"}], TOOL_SPECS)
    assert json.loads(reply.message["tool_calls"][0]["function"]["arguments"]) == {"a": 1}
    assert reply.model == "qwen2.5:7b"                              # from the settings when the reply has none


def test_a_missing_ollama_model_says_how_to_get_it(server):
    url, script, _ = server
    script.append((404, {"error": {"message": 'model "qwen2.5:7b" not found, try pulling it first'}}))
    with pytest.raises(LlmError, match="make ai") as err:
        make_chat(ollama(url))([{"role": "user", "content": "hi"}], None)
    assert err.value.status == 404


def test_readiness_checks_the_server_and_the_model(server):
    url, _, _ = server
    llm._health.clear()
    assert llm.unavailable_reason(ollama(url)) is None
    assert "not downloaded" in llm.unavailable_reason(ollama(url, llm_model="llama3.1:8b"))
    assert "not running" in llm.unavailable_reason(ollama("http://127.0.0.1:9"))
    assert llm.unavailable_reason(Settings(llm_provider="")) == "not configured"   # not Settings(): compose sets LLM_*
    assert llm.unavailable_reason(settings(url)) is None             # hosted providers aren't probed


def test_azure_request_shape_and_reply(server):
    url, _, seen = server
    reply = make_chat(settings(url))([{"role": "user", "content": "hi"}], TOOL_SPECS)
    assert reply.message["content"] == "Hi" and (reply.prompt_tokens, reply.completion_tokens) == (12, 3)
    assert seen[0]["path"] == "/openai/deployments/gpt%204o/chat/completions?api-version=2024-10-21"
    assert seen[0]["key"] == "k"
    body = seen[0]["body"]
    assert body["tool_choice"] == "auto" and len(body["tools"]) == len(TOOLS)
    assert not {"temperature", "max_tokens", "top_p", "model"} & set(body)   # Azure: any chat deployment


def test_one_retry_on_429_then_success(server):
    url, script, seen = server
    script.append((429, {"error": {"message": "slow down"}}))
    assert make_chat(ollama(url))([{"role": "user", "content": "hi"}], None).message["content"] == "Hi"
    assert len(seen) == 2


def test_errors_carry_status_and_message(server):
    url, script, _ = server
    script.append((401, {"error": {"message": "invalid subscription key"}}))
    with pytest.raises(LlmError) as err:
        make_chat(settings(url))([{"role": "user", "content": "hi"}], None)
    assert err.value.status == 401 and "invalid subscription key" in str(err.value)


def test_not_configured_is_an_error_not_a_call():
    with pytest.raises(LlmError, match="not configured"):
        make_chat(Settings(llm_provider=""))
    with pytest.raises(LlmError, match="not configured"):
        make_chat(Settings(llm_provider="ollama", llm_base_url="", llm_model=""))


def test_tool_specs_are_well_formed_and_read_only():
    names = {s["function"]["name"] for s in TOOL_SPECS}
    assert names == set(TOOLS)
    for spec in TOOL_SPECS:
        params = spec["function"]["parameters"]
        assert params["type"] == "object" and set(params["required"]) <= set(params["properties"])
    # Nothing that could return personal data or change anything.
    assert not any(w in n for n in names for w in ("student", "roster", "instructor", "user", "publish", "delete"))


def test_bad_tool_calls_become_errors_for_the_model():
    s = Settings()
    assert run_tool(None, s, "drop_everything", {})[1:] == ("unknown tool drop_everything", False)  # type: ignore[arg-type]
    result, summary, ok = run_tool(None, s, "course_overview", {"unexpected": 1})  # type: ignore[arg-type]
    assert not ok and json.loads(result)["error"].startswith("missing arguments")


def test_a_question_stops_when_its_time_budget_is_used(monkeypatch):
    """A slow model: no new round starts once the budget is spent, so the browser gets an answer, not a 504."""
    from app.assistant import ask as ask_module
    from app.assistant.llm import Completion

    clock = iter([0.0, 0.0, 400.0, 400.0, 400.0, 400.0])
    monkeypatch.setattr(ask_module.time, "perf_counter", lambda: next(clock))
    monkeypatch.setattr(ask_module, "record", lambda *a, **k: 1)
    monkeypatch.setattr(ask_module, "run_tool", lambda *a: ("{}", "ok", True))
    call = {"id": "c", "type": "function", "function": {"name": "term_trends", "arguments": "{}"}}
    replies = [Completion({"role": "assistant", "content": None, "tool_calls": [call]}, "tool_calls", 1, 1, "m")]
    s = Settings(assistant_time_budget_s=300)
    result = ask_module.ask(None, "q", None, s, chat=lambda m, t: replies.pop(0))  # type: ignore[arg-type]
    assert result["answer"] == ask_module.OUT_OF_TIME and len(result["tools"]) == 1


def test_a_call_does_not_wait_past_the_question_deadline(server):
    import time

    url, _, seen = server
    with pytest.raises(LlmError, match="ran out of time"):
        make_chat(ollama(url), deadline=time.monotonic() + 0.5)([{"role": "user", "content": "hi"}], None)
    assert seen == []                                               # no request started that couldn't finish
