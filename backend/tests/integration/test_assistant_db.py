"""The assistant and summaries against the compose database, with a scripted model instead of a real one."""

import json

import pytest

pytestmark = pytest.mark.db


def scripted(*replies):
    """A Chat that returns the given assistant messages in order and records what it was sent."""
    from app.assistant.llm import Completion

    queue, sent = list(replies), []

    def chat(messages, tools=None):
        sent.append({"messages": json.loads(json.dumps(messages, default=str)), "tools": tools})
        return Completion(queue.pop(0), "stop", 50, 10, "scripted-model")
    chat.sent = sent
    return chat


def call(name, **args):
    return {"role": "assistant", "content": None,
            "tool_calls": [{"id": f"c-{name}", "type": "function",
                            "function": {"name": name, "arguments": json.dumps(args)}}]}


def say(text):
    return {"role": "assistant", "content": text}


@pytest.fixture()
def conn(db_available):
    from sqlalchemy import text

    from app.db import get_engine

    with get_engine().connect() as c:
        yield c
        c.rollback()
        c.execute(text("DELETE FROM ai.interactions WHERE model = 'scripted-model' OR request_id = 'pytest'"))
        c.commit()


@pytest.fixture()
def configured(monkeypatch):
    from app.core.config import get_settings

    s = get_settings()
    configured = {"llm_provider": "openai", "llm_base_url": "https://example.invalid", "llm_model": "test-model"}
    for k, v in configured.items():
        monkeypatch.setattr(s, k, v)
    return s


def test_question_answered_from_tools_and_recorded(conn, configured):
    from app.assistant.ask import ask

    chat = scripted(call("search_catalog", query="algorithms", type="course"), call("term_trends"), say("Done."))
    r = ask(conn, "How is Algorithms doing?", None, configured, chat=chat, request_id="pytest")
    assert r["answer"] == "Done." and [t["name"] for t in r["tools"]] == ["search_catalog", "term_trends"]
    assert all(t["ok"] for t in r["tools"]) and (r["prompt_tokens"], r["completion_tokens"]) == (150, 30)
    # the second request carried the first tool's result, linked by the call id
    tool_msg = [m for m in chat.sent[1]["messages"] if m["role"] == "tool"][0]
    assert tool_msg["tool_call_id"] == "c-search_catalog" and "Algorithms" in tool_msg["content"]
    from sqlalchemy import text
    stored = conn.execute(text("SELECT question, status FROM ai.interactions WHERE interaction_id = :id"),
                          {"id": r["interaction_id"]}).mappings().one()
    assert stored["status"] == "answered" and stored["question"] == "How is Algorithms doing?"


def test_no_student_data_reaches_the_model(conn, configured):
    from sqlalchemy import text

    from app.assistant.ask import ask

    section = conn.execute(text("SELECT section_id FROM core.enrollments GROUP BY 1 ORDER BY count(*) DESC LIMIT 1")
                           ).scalar_one()
    chat = scripted(call("section_overview", section_id=int(section)), call("latest_forecast"), say("ok"))
    ask(conn, "Tell me about that section", None, configured, chat=chat, request_id="pytest")
    sent = json.dumps(chat.sent)
    people = conn.execute(text("""SELECT st.email, st.student_number FROM core.enrollments e
                                  JOIN core.students st USING (student_id) WHERE e.section_id = :s"""),
                          {"s": section}).all()
    assert people and not any(str(v) in sent for p in people for v in p)
    section_result = [m for m in chat.sent[1]["messages"] if m["role"] == "tool"][0]["content"]
    assert "instructor" not in json.loads(section_result)


def test_tool_errors_go_back_to_the_model(conn, configured):
    from app.assistant.ask import ask

    chat = scripted(call("course_overview", course_id=99_999_999), say("No such course."))
    r = ask(conn, "Course 99999999?", None, configured, chat=chat, request_id="pytest")
    assert r["tools"][0]["ok"] is False and "no course" in r["tools"][0]["summary"]
    assert "no course" in [m for m in chat.sent[1]["messages"] if m["role"] == "tool"][0]["content"]


def test_endless_tool_calls_stop_at_the_limit(conn, configured, monkeypatch):
    from app.assistant.ask import UNFINISHED, ask

    monkeypatch.setattr(configured, "assistant_max_tool_rounds", 3)
    r = ask(conn, "loop", None, configured, chat=scripted(*[call("term_trends")] * 3), request_id="pytest")
    assert r["answer"] == UNFINISHED and len(r["tools"]) == 3


def test_summaries_are_built_from_computed_facts_and_stored(conn, configured):
    from sqlalchemy import text

    from app.api import repository as repo
    from app.assistant import summaries

    run_id = repo.latest_forecast_run_id(conn, None)
    facts = summaries.forecast_facts(conn, run_id)
    run = repo.get_forecast_run(conn, run_id)
    assert facts["courses_forecast"] == len(run["courses"])
    assert facts["courses_over_capacity"] == sum(c["risk_flag"] == "over_capacity" for c in run["courses"])
    chat = scripted(say("Demand looks steady."))
    assert summaries.summarize_forecast(conn, run_id, configured, None, chat=chat) == "Demand looks steady."
    assert json.loads(chat.sent[0]["messages"][1]["content"])["target_term"] == run["target_term_name"]
    assert chat.sent[0]["tools"] is None
    assert summaries.stored(conn, "forecast", run_id)["summary"] == "Demand looks steady."

    batch = conn.execute(text("SELECT max(load_batch_id) FROM etl.load_batch WHERE status = 'succeeded'")).scalar_one()
    lf = summaries.load_facts(conn, int(batch))
    assert "findings_by_rule" in lf and lf["status"] == "succeeded"
    conn.execute(text("UPDATE analytics.forecast_run SET summary = NULL, summary_at = NULL "
                      "WHERE forecast_run_id = :id"), {"id": run_id})
    conn.commit()


def test_api_requires_configuration(analyst_client, monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "llm_provider", "")
    r = analyst_client.post("/api/v1/assistant/ask", json={"question": "anything?"})
    assert r.status_code == 503 and r.json()["error"]["code"] == "assistant_not_configured"
    assert analyst_client.get("/api/v1/features").json()["assistant"] is False


def test_api_ask_and_history(analyst_client, configured, monkeypatch, conn):
    from app.assistant import ask as ask_module

    monkeypatch.setattr(ask_module, "make_chat", lambda s, deadline=None: scripted(call("term_trends"), say("Steady.")))
    r = analyst_client.post("/api/v1/assistant/ask", json={"question": "How is enrollment trending?"})
    assert r.status_code == 200, r.text
    assert r.json()["answer"] == "Steady." and r.json()["tools"][0]["name"] == "term_trends"
    history = analyst_client.get("/api/v1/assistant/history").json()
    assert history[0]["question"] == "How is enrollment trending?"


def test_api_rate_limit(analyst_client, configured, monkeypatch, conn):
    from app.assistant import ask as ask_module

    monkeypatch.setattr(configured, "assistant_questions_per_hour", 0)
    monkeypatch.setattr(ask_module, "make_chat", lambda s, deadline=None: scripted(say("never")))
    r = analyst_client.post("/api/v1/assistant/ask", json={"question": "One more?"})
    assert r.status_code == 429 and r.json()["error"]["code"] == "assistant_rate_limited"
