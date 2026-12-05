"""
Tests for Interview Arena.

Run with:   python -m pytest test.py -v
(install pytest first:  python -m pip install pytest)

The tests use a temporary database and a FAKE Gemini, so they never touch
your real chats and never use your API key.
"""

import json
import sqlite3
from html import escape

import pytest

import ai_engine
import app as app_module
import database
from app import app
from ai_engine import build_prompt
from config import Config
from interview_options import (
    COMPANIES,
    ROLES,
    ROUND_NAMES,
    ROUND_CODING,
    ROUND_HR,
    build_welcome,
    normalize_round,
)


# --------------------------------------------------
# HELPERS
# --------------------------------------------------

@pytest.fixture
def client(tmp_path):
    app.config["TESTING"] = True
    app.config["DATABASE_PATH"] = str(tmp_path / "test.db")

    # Start every test with a clean in-memory state.
    app_module.ACTIVE_STREAMS.clear()
    app_module._claimed_owners.clear()

    with app.test_client() as test_client:
        yield test_client


def parse_events(body):
    """Turn the server-sent-event text into a list of (event, data)."""
    events = []

    for block in body.strip().split("\n\n"):
        name = None
        data = None

        for line in block.splitlines():
            if line.startswith("event:"):
                name = line[6:].strip()
            elif line.startswith("data:"):
                data = json.loads(line[5:].strip())

        if name:
            events.append((name, data))

    return events


def install_fake_gemini(monkeypatch, chunks=None, error=None):
    captured = {}

    def fake_stream(company, role, interview_round, history,
                    latest_message, **kwargs):
        captured["company"] = company
        captured["role"] = role
        captured["round"] = interview_round
        captured["latest"] = latest_message
        captured["kwargs"] = kwargs

        if error:
            raise error

        for chunk in (chunks or ["**Feedback:** Good. ", "**Next Question:** Why?"]):
            yield chunk

    monkeypatch.setattr(app_module, "stream_interview_reply", fake_stream)

    return captured


def start_chat(client, company, role, round_name):
    response = client.post("/start-interview", data={
        "company": company,
        "role": role,
        "round": round_name
    })

    assert response.status_code == 302
    chat_id = int(response.headers["Location"].split("chat_id=")[1])

    return chat_id


# --------------------------------------------------
# PAGES AND SELECTION LISTS
# --------------------------------------------------

def test_home_page_loads(client):
    assert client.get("/").status_code == 200


def test_lists_have_no_duplicates_and_right_sizes():
    assert len(COMPANIES) == 16 and len(set(COMPANIES)) == 16
    assert len(ROLES) == 12 and len(set(ROLES)) == 12
    assert len(ROUND_NAMES) == 7 and len(set(ROUND_NAMES)) == 7


def test_all_companies_and_rounds_are_selectable_on_the_page(client):
    html = client.get("/").get_data(as_text=True)

    # Jinja escapes characters such as "&" (it writes "&amp;"), so the
    # expected text is escaped the same way before comparing.
    for company in COMPANIES:
        assert f'value="{escape(company)}"' in html

    for role in ROLES:
        assert f'value="{escape(role)}"' in html

    for round_name in ROUND_NAMES:
        assert f'value="{escape(round_name)}"' in html


# --------------------------------------------------
# START INTERVIEW: COMPANY, ROLE, ROUND REACH THE DATABASE
# --------------------------------------------------

def test_every_company_and_round_is_saved_correctly(client):
    for company in COMPANIES:
        chat_id = start_chat(client, company, "Python Developer", ROUND_HR)
        chat = client.get(f"/api/chats/{chat_id}").get_json()["chat"]
        assert chat["company"] == company

    for round_name in ROUND_NAMES:
        chat_id = start_chat(client, "Google", "Java Developer", round_name)
        chat = client.get(f"/api/chats/{chat_id}").get_json()["chat"]
        assert chat["interview_round"] == round_name
        assert chat["role"] == "Java Developer"


def test_unknown_values_fall_back_to_defaults(client):
    chat_id = start_chat(client, "NotACompany", "NotARole", "NotARound")
    chat = client.get(f"/api/chats/{chat_id}").get_json()["chat"]

    assert chat["company"] == "TCS"
    assert chat["role"] == "Frontend Developer"
    assert chat["interview_round"] in ROUND_NAMES


def test_old_round_names_are_converted(client):
    chat_id = start_chat(client, "TCS", "Python Developer", "HR")
    chat = client.get(f"/api/chats/{chat_id}").get_json()["chat"]

    assert chat["interview_round"] == ROUND_HR
    assert normalize_round("Coding") == ROUND_CODING
    assert normalize_round("Technical").startswith("Technical Interview")


def test_new_chat_api_keeps_settings_and_saves_welcome(client):
    response = client.post("/api/chats", json={
        "company": "Flipkart",
        "role": "Data Analyst",
        "round": ROUND_CODING
    })

    assert response.status_code == 201
    result = response.get_json()

    assert result["chat"]["company"] == "Flipkart"
    assert len(result["messages"]) == 1
    assert "SQL" in result["messages"][0]["content"]


# --------------------------------------------------
# WELCOME MESSAGE AND PROMPT BEHAVE DIFFERENTLY PER ROUND
# --------------------------------------------------

def test_coding_welcome_has_no_hr_question_and_hr_welcome_has_no_code():
    coding = build_welcome("Google", "Python Developer", ROUND_CODING)
    hr = build_welcome("Google", "Python Developer", ROUND_HR)

    assert "introduce yourself" not in coding.lower()
    assert "Coding Problem" in coding
    assert "Introduction" in hr
    assert "Coding Problem" not in hr


def test_welcome_does_not_claim_official_questions():
    text = build_welcome("Amazon", "Software Engineer", ROUND_HR)
    assert "not official Amazon questions" in text


def test_prompt_contains_company_role_round_and_round_rules():
    prompt = build_prompt(
        "Adobe", "UI/UX Designer", ROUND_CODING,
        [], "my answer", candidate_intro="I am Asha", questions_asked=3
    )

    assert "Company: Adobe" in prompt
    assert "Position: UI/UX Designer" in prompt
    assert ROUND_CODING in prompt
    assert "Do NOT ask HR" in prompt
    assert "I am Asha" in prompt
    assert "NEVER say or imply" in prompt


def test_prompt_for_hr_round_forbids_coding():
    prompt = build_prompt("TCS", "Python Developer", ROUND_HR, [], "hi")
    assert "Do NOT ask coding or technical questions" in prompt


def test_legacy_round_still_gets_round_rules():
    prompt = build_prompt("TCS", "Python Developer", "Aptitude", [], "hi")
    assert "aptitude-test examiner" in prompt


# --------------------------------------------------
# STREAMING
# --------------------------------------------------

def test_stream_reaches_gemini_with_selected_context(client, monkeypatch):
    captured = install_fake_gemini(monkeypatch)
    chat_id = start_chat(client, "Oracle", "Java Developer", ROUND_CODING)

    response = client.post(
        f"/api/chats/{chat_id}/messages/stream",
        json={"message": "My answer"}
    )

    assert response.status_code == 200

    events = parse_events(response.get_data(as_text=True))
    names = [name for name, _ in events]

    assert names[0] == "start"
    assert names[-1] == "done"
    assert "chunk" in names
    assert events[0][1]["user_message_id"]

    assert captured["company"] == "Oracle"
    assert captured["role"] == "Java Developer"
    assert captured["round"] == ROUND_CODING
    assert captured["latest"] == "My answer"

    messages = client.get(f"/api/chats/{chat_id}").get_json()["messages"]

    assert [m["role"] for m in messages] == ["assistant", "user", "assistant"]
    assert messages[-1]["status"] == "complete"
    assert "Next Question" in messages[-1]["content"]


def test_stream_error_is_reported_and_message_marked_interrupted(client, monkeypatch):
    install_fake_gemini(monkeypatch, error=RuntimeError("503 unavailable"))
    chat_id = start_chat(client, "TCS", "Python Developer", ROUND_HR)

    response = client.post(
        f"/api/chats/{chat_id}/messages/stream",
        json={"message": "Hello"}
    )

    events = parse_events(response.get_data(as_text=True))

    assert events[-1][0] == "error"
    assert "busy" in events[-1][1]["error"]

    messages = client.get(f"/api/chats/{chat_id}").get_json()["messages"]
    assert messages[-1]["status"] == "interrupted"


def test_retry_does_not_save_the_answer_twice(client, monkeypatch):
    install_fake_gemini(monkeypatch, error=RuntimeError("503 unavailable"))
    chat_id = start_chat(client, "TCS", "Python Developer", ROUND_HR)

    first = client.post(
        f"/api/chats/{chat_id}/messages/stream",
        json={"message": "My answer"}
    )

    user_id = parse_events(first.get_data(as_text=True))[0][1]["user_message_id"]

    install_fake_gemini(monkeypatch)

    second = client.post(
        f"/api/chats/{chat_id}/messages/stream",
        json={"message": "My answer", "retry": True, "message_id": user_id}
    )

    assert parse_events(second.get_data(as_text=True))[-1][0] == "done"

    messages = client.get(f"/api/chats/{chat_id}").get_json()["messages"]
    user_messages = [m for m in messages if m["role"] == "user"]

    assert len(user_messages) == 1


def test_first_answer_is_passed_as_candidate_intro(client, monkeypatch):
    captured = install_fake_gemini(monkeypatch)
    chat_id = start_chat(client, "TCS", "Python Developer", ROUND_HR)

    client.post(
        f"/api/chats/{chat_id}/messages/stream",
        json={"message": "I am Asha, a BCA student."}
    ).get_data()

    client.post(
        f"/api/chats/{chat_id}/messages/stream",
        json={"message": "My second answer"}
    ).get_data()

    assert captured["kwargs"]["candidate_intro"] == "I am Asha, a BCA student."
    assert captured["kwargs"]["questions_asked"] >= 2


def test_empty_message_is_rejected(client):
    chat_id = start_chat(client, "TCS", "Python Developer", ROUND_HR)

    response = client.post(
        f"/api/chats/{chat_id}/messages/stream",
        json={"message": "   "}
    )

    assert response.status_code == 400


# --------------------------------------------------
# CHAT HISTORY, NEW CHAT, DELETE
# --------------------------------------------------

def test_recent_chats_and_delete(client):
    first = start_chat(client, "Google", "Python Developer", ROUND_HR)
    second = start_chat(client, "TCS", "Java Developer", ROUND_CODING)

    chats = client.get("/api/chats").get_json()["chats"]
    assert {chat["id"] for chat in chats} == {first, second}

    assert client.delete(f"/api/chats/{first}").status_code == 200
    assert client.get(f"/api/chats/{first}").status_code == 404

    chats = client.get("/api/chats").get_json()["chats"]
    assert [chat["id"] for chat in chats] == [second]


def test_error_message_does_not_mistake_generatecontent_for_rate_limit():
    text = app_module.friendly_error(
        RuntimeError("404 NOT_FOUND model not supported for generateContent")
    )

    assert "limit" not in text
    assert "unavailable" in text


# ==================================================
# NEW TESTS (Interview Arena 3.0)
# ==================================================

def make_chat(client, company="Google"):
    return start_chat(client, company, "Python Developer", ROUND_HR)


def listed(client, chat_id=None):
    chats = client.get("/api/chats").get_json()["chats"]
    return chats if chat_id is None else next(c for c in chats if c["id"] == chat_id)


# ---------- rename ----------

def test_rename_chat_is_saved_trimmed_and_visible(client):
    chat_id = make_chat(client)

    response = client.patch(
        f"/api/chats/{chat_id}", json={"title": "   Google   prep  "}
    )

    assert response.status_code == 200
    assert response.get_json()["chat"]["title"] == "Google prep"
    assert listed(client, chat_id)["title"] == "Google prep"
    assert client.get(f"/api/chats/{chat_id}").get_json()["chat"]["title"] == "Google prep"


def test_rename_rejects_empty_and_too_long_titles(client):
    chat_id = make_chat(client)

    assert client.patch(f"/api/chats/{chat_id}", json={"title": "   "}).status_code == 400
    assert client.patch(f"/api/chats/{chat_id}", json={"title": "x" * 81}).status_code == 400
    assert client.patch(f"/api/chats/{chat_id}", json={}).status_code == 400


def test_automatic_title_never_overwrites_a_custom_title(client, monkeypatch):
    install_fake_gemini(monkeypatch)
    chat_id = make_chat(client)

    client.patch(f"/api/chats/{chat_id}", json={"title": "My plan"})
    client.post(
        f"/api/chats/{chat_id}/messages/stream", json={"message": "Hello there"}
    ).get_data()

    assert listed(client, chat_id)["title"] == "My plan"


def test_automatic_title_still_works_without_rename(client, monkeypatch):
    install_fake_gemini(monkeypatch)
    chat_id = make_chat(client)

    client.post(
        f"/api/chats/{chat_id}/messages/stream", json={"message": "Hello there"}
    ).get_data()

    assert listed(client, chat_id)["title"] == "Hello there"


# ---------- pin / unpin ----------

def test_pinned_chats_come_first_and_unpin_restores_order(client):
    first = make_chat(client)
    second = make_chat(client)
    third = make_chat(client)

    assert [c["id"] for c in listed(client)] == [third, second, first]

    response = client.patch(f"/api/chats/{first}", json={"pinned": True})
    assert response.status_code == 200
    assert response.get_json()["chat"]["pinned"] is True

    # Pinned chat stays on top, and the pin survives a "refresh".
    assert listed(client)[0]["id"] == first
    assert listed(client, first)["pinned"] is True

    client.patch(f"/api/chats/{first}", json={"pinned": False})

    assert [c["id"] for c in listed(client)] == [third, second, first]


def test_pinned_value_must_be_true_or_false(client):
    chat_id = make_chat(client)

    assert client.patch(f"/api/chats/{chat_id}", json={"pinned": "yes"}).status_code == 400


# ---------- archive / restore ----------

def test_archive_hides_nothing_permanently_and_restore_works(client, monkeypatch):
    install_fake_gemini(monkeypatch)
    chat_id = make_chat(client)

    client.post(
        f"/api/chats/{chat_id}/messages/stream", json={"message": "Answer"}
    ).get_data()

    response = client.patch(f"/api/chats/{chat_id}", json={"archived": True})
    assert response.get_json()["chat"]["archived"] is True

    # Archived chats are flagged (the sidebar shows them in their own section).
    assert listed(client, chat_id)["archived"] is True

    # Nothing was deleted: the conversation is still complete.
    saved = client.get(f"/api/chats/{chat_id}").get_json()["messages"]
    assert [m["role"] for m in saved] == ["assistant", "user", "assistant"]

    client.patch(f"/api/chats/{chat_id}", json={"archived": False})
    assert listed(client, chat_id)["archived"] is False


def test_archiving_unpins_and_archived_chat_cannot_be_pinned(client):
    chat_id = make_chat(client)

    client.patch(f"/api/chats/{chat_id}", json={"pinned": True})
    client.patch(f"/api/chats/{chat_id}", json={"archived": True})

    chat = listed(client, chat_id)
    assert chat["archived"] is True and chat["pinned"] is False

    response = client.patch(f"/api/chats/{chat_id}", json={"pinned": True})
    assert response.status_code == 409


# ---------- search ----------

def test_search_finds_titles_and_message_text(client, monkeypatch):
    install_fake_gemini(monkeypatch, chunks=["Tell me about recursion."])
    first = make_chat(client)
    second = make_chat(client)

    client.patch(f"/api/chats/{first}", json={"title": "Banking round"})
    client.post(
        f"/api/chats/{second}/messages/stream", json={"message": "I like graphs"}
    ).get_data()

    by_title = client.get("/api/chats?q=bank").get_json()["chats"]
    by_text = client.get("/api/chats?q=recursion").get_json()["chats"]
    nothing = client.get("/api/chats?q=zzzz").get_json()["chats"]
    wildcard = client.get("/api/chats?q=%25").get_json()["chats"]

    assert [c["id"] for c in by_title] == [first]
    assert [c["id"] for c in by_text] == [second]
    assert nothing == []
    assert wildcard == []  # "%" is searched literally, not as a wildcard


# ---------- share / revoke ----------

def test_chats_are_private_by_default(client):
    chat_id = make_chat(client)

    assert client.get(f"/api/chats/{chat_id}/share").get_json()["shared"] is False
    assert listed(client, chat_id)["shared"] is False
    assert "share_token" not in client.get(f"/api/chats/{chat_id}").get_json()["chat"]


def test_sharing_needs_explicit_confirmation(client):
    chat_id = make_chat(client)

    assert client.post(f"/api/chats/{chat_id}/share", json={}).status_code == 400
    assert client.post(
        f"/api/chats/{chat_id}/share", json={"confirm": "true"}
    ).status_code == 400
    assert client.get(f"/api/chats/{chat_id}/share").get_json()["shared"] is False


def test_share_link_works_for_anyone_then_revoke_kills_it(client):
    chat_id = make_chat(client)

    shared = client.post(
        f"/api/chats/{chat_id}/share", json={"confirm": True}
    ).get_json()

    assert shared["shared"] is True
    path = "/share/" + shared["share_url"].split("/share/")[1]

    # A stranger with a brand new browser can read it.
    stranger = app.test_client()
    page = stranger.get(path)

    assert page.status_code == 200
    assert "Google" in page.get_data(as_text=True)
    assert page.headers["Cache-Control"] == "no-store"
    assert "noindex" in page.headers["X-Robots-Tag"]

    # The stranger still cannot use the owner API.
    assert stranger.get(f"/api/chats/{chat_id}").status_code == 404

    revoked = client.delete(f"/api/chats/{chat_id}/share").get_json()

    assert revoked["shared"] is False
    assert stranger.get(path).status_code == 404

    # Sharing again creates a NEW link; the old one stays dead.
    again = client.post(
        f"/api/chats/{chat_id}/share", json={"confirm": True}
    ).get_json()

    assert again["share_url"] != shared["share_url"]
    assert stranger.get(path).status_code == 404


def test_unknown_share_token_is_404(client):
    assert client.get("/share/not-a-real-token").status_code == 404


# ---------- delete ----------

def test_delete_removes_chat_and_all_its_messages(client, monkeypatch):
    install_fake_gemini(monkeypatch)
    chat_id = make_chat(client)

    client.post(
        f"/api/chats/{chat_id}/messages/stream", json={"message": "Answer"}
    ).get_data()

    assert client.delete(f"/api/chats/{chat_id}").status_code == 200

    with app.app_context():
        assert database.get_messages(chat_id) == []

    assert client.delete(f"/api/chats/{chat_id}").status_code == 404



def in_thread(function):
    """
    Run a block of requests in another thread. An open (unbuffered) stream
    keeps its request context alive, and Flask does not allow other requests
    to be mixed into that same thread.
    """
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(1) as pool:
        return pool.submit(function).result(timeout=20)


def same_browser(client):
    """A second test client that shares the first client's owner cookie."""
    other = app.test_client()
    other.set_cookie("arena_owner", client.get_cookie("arena_owner").value)
    return other


# ---------- cancellation ----------

def test_closing_the_stream_keeps_partial_text_as_interrupted(client, monkeypatch):
    install_fake_gemini(monkeypatch, chunks=["Part one. ", "Part two. ", "Part three."])
    chat_id = make_chat(client)

    response = client.post(
        f"/api/chats/{chat_id}/messages/stream",
        json={"message": "My answer"},
        buffered=False
    )

    stream = iter(response.response)

    next(stream)  # start event
    next(stream)  # first chunk

    response.close()  # the browser pressed Stop / closed the tab

    messages = client.get(f"/api/chats/{chat_id}").get_json()["messages"]

    assert messages[-1]["role"] == "assistant"
    assert messages[-1]["status"] == "interrupted"
    assert messages[-1]["content"].startswith("Part one.")
    assert "Part three." not in messages[-1]["content"]

    # The chat still works afterwards.
    install_fake_gemini(monkeypatch)
    follow_up = client.post(
        f"/api/chats/{chat_id}/messages/stream", json={"message": "Next"}
    )

    assert parse_events(follow_up.get_data(as_text=True))[-1][0] == "done"
    assert app_module.ACTIVE_STREAMS == {}


def test_cancel_endpoint_lets_a_new_answer_take_over(client, monkeypatch):
    install_fake_gemini(monkeypatch, chunks=["One. ", "Two. ", "Three."])
    chat_id = make_chat(client)

    first = client.post(
        f"/api/chats/{chat_id}/messages/stream",
        json={"message": "First"},
        buffered=False
    )

    next(iter(first.response))  # the first answer is now "in progress"

    def scenario():
        other = same_browser(client)

        # A second answer is refused while the first one is running.
        blocked = other.post(
            f"/api/chats/{chat_id}/messages/stream", json={"message": "Second"}
        )

        cancel = other.post(f"/api/chats/{chat_id}/cancel").get_json()

        second = other.post(
            f"/api/chats/{chat_id}/messages/stream", json={"message": "Second"}
        )

        return (
            blocked.status_code, cancel, second.status_code,
            parse_events(second.get_data(as_text=True))
        )

    blocked_status, cancel, second_status, events = in_thread(scenario)

    assert blocked_status == 409
    assert cancel["cancelled"] is True
    assert second_status == 200
    assert events[-1][0] == "done"

    first.close()

    messages = client.get(f"/api/chats/{chat_id}").get_json()["messages"]
    statuses = [m["status"] for m in messages if m["role"] == "assistant"]

    assert "interrupted" in statuses and statuses[-1] == "complete"


# ---------- duplicate submissions ----------

def test_duplicate_submission_is_refused_and_not_saved_twice(client, monkeypatch):
    install_fake_gemini(monkeypatch, chunks=["Slow ", "answer."])
    chat_id = make_chat(client)

    running = client.post(
        f"/api/chats/{chat_id}/messages/stream",
        json={"message": "Same answer"},
        buffered=False
    )

    next(iter(running.response))

    duplicate = in_thread(lambda: same_browser(client).post(
        f"/api/chats/{chat_id}/messages/stream", json={"message": "Same answer"}
    ))

    assert duplicate.status_code == 409

    running.close()

    messages = client.get(f"/api/chats/{chat_id}").get_json()["messages"]

    assert [m["content"] for m in messages if m["role"] == "user"] == ["Same answer"]


# ---------- timeout and recovery ----------

def test_timeout_is_reported_with_a_clear_message(client, monkeypatch):
    install_fake_gemini(monkeypatch, error=RuntimeError("Request timed out"))
    chat_id = make_chat(client)

    response = client.post(
        f"/api/chats/{chat_id}/messages/stream", json={"message": "Hi"}
    )

    events = parse_events(response.get_data(as_text=True))

    assert events[-1][0] == "error"
    assert "timed out" in events[-1][1]["error"]


def test_chat_recovers_after_an_api_error(client, monkeypatch):
    install_fake_gemini(monkeypatch, error=RuntimeError("429 RESOURCE_EXHAUSTED"))
    chat_id = make_chat(client)

    failed = client.post(
        f"/api/chats/{chat_id}/messages/stream", json={"message": "First"}
    )

    assert "limit" in parse_events(failed.get_data(as_text=True))[-1][1]["error"]
    assert app_module.ACTIVE_STREAMS == {}  # nothing stays "in progress"

    install_fake_gemini(monkeypatch)

    worked = client.post(
        f"/api/chats/{chat_id}/messages/stream", json={"message": "Second"}
    )

    assert parse_events(worked.get_data(as_text=True))[-1][0] == "done"


def test_done_event_reports_latency(client, monkeypatch):
    install_fake_gemini(monkeypatch)
    chat_id = make_chat(client)

    response = client.post(
        f"/api/chats/{chat_id}/messages/stream", json={"message": "Hi"}
    )

    done = parse_events(response.get_data(as_text=True))[-1][1]

    assert isinstance(done["ttft_ms"], int)
    assert done["total_ms"] >= done["ttft_ms"]


def test_database_error_gives_a_friendly_message():
    assert "database" in app_module.friendly_error(sqlite3.OperationalError("locked"))


# ---------- ai_engine: retries ----------

class FakeApiError(Exception):
    def __init__(self, code, message):
        super().__init__(f"{code} {message}")
        self.code = code


class FakeChunk:
    def __init__(self, text):
        self.text = text


class FakeGeminiClient:
    """`script` has one entry per call: an exception or a list of texts."""

    def __init__(self, script):
        self.script = list(script)
        self.calls = []
        self.models = self

    def generate_content_stream(self, model, contents, config):
        self.calls.append(model)
        step = self.script.pop(0)

        if isinstance(step, Exception):
            raise step

        return iter(FakeChunk(text) for text in step)


def use_fake_client(monkeypatch, script, models=("model-a", "model-b")):
    fake = FakeGeminiClient(script)

    monkeypatch.setattr(ai_engine, "get_client", lambda: fake)
    monkeypatch.setattr(
        ai_engine, "iter_model_candidates", lambda client, limit: iter(models)
    )
    monkeypatch.setattr(ai_engine.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(Config, "GEMINI_RETRIES_PER_MODEL", 1)

    return fake


def run_engine(meta=None):
    return list(ai_engine.stream_interview_reply(
        "TCS", "Python Developer", ROUND_HR, [], "hello", meta=meta
    ))


def test_rate_limit_is_retried_once_on_the_same_model(monkeypatch):
    fake = use_fake_client(
        monkeypatch, [FakeApiError(429, "RESOURCE_EXHAUSTED"), ["Hello"]]
    )
    meta = {}

    assert run_engine(meta) == ["Hello"]
    assert fake.calls == ["model-a", "model-a"]
    assert meta["model"] == "model-a"


def test_authentication_errors_are_never_retried(monkeypatch):
    fake = use_fake_client(monkeypatch, [FakeApiError(403, "API key not valid")])

    with pytest.raises(FakeApiError):
        run_engine()

    assert fake.calls == ["model-a"]


def test_invalid_requests_are_never_retried(monkeypatch):
    fake = use_fake_client(monkeypatch, [FakeApiError(400, "INVALID_ARGUMENT")])

    with pytest.raises(FakeApiError):
        run_engine()

    assert fake.calls == ["model-a"]


def test_missing_model_falls_back_to_the_next_model(monkeypatch):
    fake = use_fake_client(
        monkeypatch, [FakeApiError(404, "NOT_FOUND"), ["From B"]]
    )

    assert run_engine() == ["From B"]
    assert fake.calls == ["model-a", "model-b"]


def test_persistent_rate_limit_switches_model_after_one_retry(monkeypatch):
    fake = use_fake_client(monkeypatch, [
        FakeApiError(429, "quota"), FakeApiError(429, "quota"), ["From B"]
    ])

    assert run_engine() == ["From B"]
    assert fake.calls == ["model-a", "model-a", "model-b"]


def test_models_are_never_switched_after_partial_text(monkeypatch):
    class BreakingStream:
        def __iter__(self):
            yield FakeChunk("Half an answer")
            raise FakeApiError(503, "unavailable")

    fake = use_fake_client(monkeypatch, [])
    fake.script = [BreakingStream()]
    fake.generate_content_stream = lambda model, contents, config: (
        fake.calls.append(model) or fake.script.pop(0)
    )

    received = []

    with pytest.raises(RuntimeError, match="interrupted"):
        for piece in ai_engine.stream_interview_reply(
            "TCS", "Python Developer", ROUND_HR, [], "hello"
        ):
            received.append(piece)

    assert received == ["Half an answer"]
    assert fake.calls == ["model-a"]


def test_all_models_failing_gives_a_clear_error(monkeypatch):
    use_fake_client(monkeypatch, [
        FakeApiError(503, "unavailable"), FakeApiError(503, "unavailable"),
        FakeApiError(503, "unavailable"), FakeApiError(503, "unavailable"),
    ])

    with pytest.raises(RuntimeError, match="All available Gemini models failed"):
        run_engine()


def test_classify_error():
    assert ai_engine.classify_error(FakeApiError(401, "x")) == "auth"
    assert ai_engine.classify_error(FakeApiError(429, "x")) == "rate"
    assert ai_engine.classify_error(FakeApiError(404, "x")) == "model"
    assert ai_engine.classify_error(FakeApiError(400, "x")) == "invalid"
    assert ai_engine.classify_error(FakeApiError(503, "x")) == "transient"
    assert ai_engine.classify_error(RuntimeError("weird")) == "other"


def test_model_list_is_not_fetched_when_configured_models_are_enough(monkeypatch):
    def boom(client):
        raise AssertionError("discover_models must not run")

    monkeypatch.setattr(ai_engine, "discover_models", boom)
    monkeypatch.setattr(Config, "GEMINI_MODEL", "model-a")
    monkeypatch.setattr(Config, "GEMINI_FALLBACK_MODELS", [])

    assert next(ai_engine.iter_model_candidates(None, 4)) == "model-a"


def test_prompt_does_not_repeat_the_intro_when_it_is_already_in_history():
    history = [{"role": "user", "content": "I am Asha"}]

    inside = build_prompt("TCS", "Python Developer", ROUND_HR, history, "hi",
                          candidate_intro="I am Asha")
    outside = build_prompt("TCS", "Python Developer", ROUND_HR, [], "hi",
                           candidate_intro="I am Asha")

    assert inside.count("I am Asha") == 1
    assert outside.count("I am Asha") == 1
    assert "CANDIDATE'S FIRST ANSWER" in outside
    assert "CANDIDATE'S FIRST ANSWER" not in inside


# ---------- database migration ----------

def create_old_database(path):
    """The schema used before version 3.0 (no owner, pin, archive, share)."""
    conn = sqlite3.connect(path)

    conn.executescript("""
        CREATE TABLE chats (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL DEFAULT 'New Interview',
            company TEXT NOT NULL,
            role TEXT NOT NULL,
            interview_round TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id INTEGER NOT NULL,
            role TEXT NOT NULL CHECK(role IN ('user', 'assistant')),
            content TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'complete',
            created_at TEXT NOT NULL,
            FOREIGN KEY(chat_id) REFERENCES chats(id) ON DELETE CASCADE
        );
        INSERT INTO chats (title, company, role, interview_round, created_at, updated_at)
        VALUES ('Old interview', 'TCS', 'Python Developer', 'HR Interview',
                '2025-01-01T10:00:00+00:00', '2025-01-01T10:00:00+00:00');
        INSERT INTO messages (chat_id, role, content, status, created_at)
        VALUES (1, 'assistant', 'Old welcome', 'complete', '2025-01-01T10:00:00+00:00'),
               (1, 'user', 'Old answer', 'complete', '2025-01-01T10:01:00+00:00');
    """)

    conn.commit()
    conn.close()


def test_migration_keeps_old_chats_and_adds_columns(client, tmp_path):
    path = tmp_path / "old.db"
    create_old_database(path)
    app.config["DATABASE_PATH"] = str(path)

    with app.app_context():
        chats = database.list_chats(None)  # triggers the migration
        messages = database.get_messages(1)

    conn = sqlite3.connect(path)
    columns = {row[1] for row in conn.execute("PRAGMA table_info(chats)")}
    row = conn.execute(
        "SELECT title, pinned, archived, share_enabled, owner_id FROM chats"
    ).fetchone()
    conn.close()

    assert set(database.CHAT_COLUMNS) <= columns
    assert row == ("Old interview", 0, 0, 0, None)
    assert [m["content"] for m in messages] == ["Old welcome", "Old answer"]
    assert chats == []  # ownerless chats belong to nobody until claimed

    # A backup of the old database was made first.
    assert (tmp_path / "old.db.bak-before-v3").exists()


def test_migration_is_safe_to_run_twice(client, tmp_path):
    path = tmp_path / "twice.db"
    create_old_database(path)
    app.config["DATABASE_PATH"] = str(path)

    with app.app_context():
        database.init_db()

    database._ready_paths.clear()

    with app.app_context():
        database.init_db()
        assert len(database.get_messages(1)) == 2


def test_first_browser_claims_old_chats_and_others_cannot_see_them(client, tmp_path):
    path = tmp_path / "legacy.db"
    create_old_database(path)
    app.config["DATABASE_PATH"] = str(path)

    owner = app.test_client()
    other = app.test_client()

    assert [c["title"] for c in owner.get("/api/chats").get_json()["chats"]] == ["Old interview"]
    assert other.get("/api/chats").get_json()["chats"] == []
    assert other.get("/api/chats/1").status_code == 404


# ---------- privacy and ownership ----------

def test_other_browsers_cannot_touch_my_chats(client, monkeypatch):
    install_fake_gemini(monkeypatch)
    chat_id = make_chat(client)

    intruder = app.test_client()

    assert intruder.get("/api/chats").get_json()["chats"] == []
    assert intruder.get(f"/api/chats/{chat_id}").status_code == 404
    assert intruder.get(f"/chat?chat_id={chat_id}").status_code == 404
    assert intruder.patch(f"/api/chats/{chat_id}", json={"title": "Hacked"}).status_code == 404
    assert intruder.patch(f"/api/chats/{chat_id}", json={"pinned": True}).status_code == 404
    assert intruder.delete(f"/api/chats/{chat_id}").status_code == 404
    assert intruder.get(f"/api/chats/{chat_id}/share").status_code == 404
    assert intruder.post(f"/api/chats/{chat_id}/share", json={"confirm": True}).status_code == 404
    assert intruder.delete(f"/api/chats/{chat_id}/share").status_code == 404
    assert intruder.post(f"/api/chats/{chat_id}/cancel").status_code == 404
    assert intruder.post(
        f"/api/chats/{chat_id}/messages/stream", json={"message": "Hi"}
    ).status_code == 404

    # Nothing changed for the real owner.
    chat = client.get(f"/api/chats/{chat_id}").get_json()
    assert chat["chat"]["title"] == "New Interview"
    assert len(chat["messages"]) == 1


def test_owner_cookie_is_http_only(client):
    response = client.get("/")
    cookie = response.headers.get("Set-Cookie", "")

    assert "arena_owner=" in cookie
    assert "HttpOnly" in cookie
    assert "SameSite=Lax" in cookie


def test_forged_owner_cookie_does_not_expose_other_chats(client):
    chat_id = make_chat(client)

    forger = app.test_client()
    forger.set_cookie("arena_owner", "a" * 32)

    assert forger.get(f"/api/chats/{chat_id}").status_code == 404