from flask import (
    Flask, Response, abort, g, jsonify, make_response, redirect,
    render_template, request, stream_with_context, url_for
)
from dotenv import load_dotenv
import json
import logging
import re
import secrets
import sqlite3
import threading
import time

# Load .env before importing application configuration.
load_dotenv()

from config import Config
from database import (
    claim_legacy_chats,
    create_chat,
    delete_chat,
    get_chat,
    get_messages,
    get_shared_chat,
    list_chats,
    save_message,
    set_share,
    update_chat,
    update_message
)
from ai_engine import stream_interview_reply
from interview_options import (
    COMPANIES,
    DEFAULTS,
    ROLES,
    ROUND_NAMES,
    build_welcome,
    canonical_choice,
    normalize_round,
)


app = Flask(__name__)
app.config.from_object(Config)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


# --------------------------------------------------
# WHO OWNS WHAT
# --------------------------------------------------
# There are no user accounts. Every browser gets a random, secret owner id
# in an HttpOnly cookie. A chat can only be read, changed, shared, deleted
# or answered by the browser that created it.

OWNER_COOKIE = "arena_owner"
OWNER_PATTERN = re.compile(r"^[A-Za-z0-9_-]{16,64}$")

_claimed_owners = set()


@app.before_request
def identify_owner():
    cookie = request.cookies.get(OWNER_COOKIE, "")

    if OWNER_PATTERN.match(cookie):
        g.owner_id = cookie
        g.new_owner = False
    else:
        g.owner_id = secrets.token_urlsafe(24)
        g.new_owner = True


@app.after_request
def finish_response(response):
    if getattr(g, "new_owner", False):
        response.set_cookie(
            OWNER_COOKIE,
            g.owner_id,
            max_age=60 * 60 * 24 * 365,
            httponly=True,
            samesite="Lax",
            secure=request.is_secure
        )

    response.headers.setdefault("X-Content-Type-Options", "nosniff")

    return response


def owner():
    """The current browser's owner id (old, ownerless chats are claimed once)."""
    if g.owner_id not in _claimed_owners:
        claim_legacy_chats(g.owner_id)
        _claimed_owners.add(g.owner_id)

    return g.owner_id


def public_chat(chat):
    """The chat fields that are safe to send to the browser."""
    if not chat:
        return None

    shared = bool(chat.get("share_enabled"))

    result = {
        "id": chat["id"],
        "title": chat["title"],
        "company": chat["company"],
        "role": chat["role"],
        "interview_round": chat["interview_round"],
        "created_at": chat["created_at"],
        "updated_at": chat["updated_at"],
        "pinned": bool(chat.get("pinned")),
        "archived": bool(chat.get("archived")),
        "shared": shared,
    }

    if "message_count" in chat:
        result["message_count"] = chat["message_count"]

    return result


def share_info(chat):
    shared = bool(chat.get("share_enabled") and chat.get("share_token"))

    return {
        "shared": shared,
        "share_url": (
            url_for("shared_chat", token=chat["share_token"], _external=True)
            if shared else None
        )
    }


def setting(value, fallback, limit=100):
    value = str(value or "").strip()
    return value[:limit] if value else fallback


def clean_interview_settings(company, role, round_name):
    """
    Accept only the official companies, roles and rounds.
    Spelling/case differences are fixed, and old round names such as
    "HR" are converted. Anything unknown falls back to the default.
    """
    clean_company = canonical_choice(company, COMPANIES)
    clean_role = canonical_choice(role, ROLES)
    clean_round = normalize_round(round_name)

    if not clean_company and company:
        logger.warning("Unknown company %r. Using default.", company)

    if not clean_role and role:
        logger.warning("Unknown role %r. Using default.", role)

    if not clean_round and round_name:
        logger.warning("Unknown round %r. Using default.", round_name)

    return (
        clean_company or DEFAULTS["company"],
        clean_role or DEFAULTS["role"],
        clean_round or DEFAULTS["round"]
    )


# --------------------------------------------------
# MAIN PAGES
# --------------------------------------------------

@app.get("/")
@app.get("/interview-arena")
def interview_arena():
    return render_template(
        "interview.html",
        companies=COMPANIES,
        roles=ROLES,
        rounds=ROUND_NAMES,
        defaults=DEFAULTS
    )


@app.get("/home-page")
def home():
    return render_template(
        "chat.html",
        company=DEFAULTS["company"],
        role=DEFAULTS["role"],
        interview_round=DEFAULTS["round"]
    )


@app.post("/start-interview")
def start_interview():
    company, role, round_name = clean_interview_settings(
        request.form.get("company"),
        request.form.get("role"),
        request.form.get("round")
    )

    # Save the conversation BEFORE redirecting to the chat page.
    chat_id = create_chat(
        company,
        role,
        round_name,
        build_welcome(company, role, round_name),
        owner_id=owner()
    )

    logger.info(
        "New interview saved. Chat ID: %s | %s | %s | %s",
        chat_id, company, role, round_name
    )

    return redirect(url_for("chat_page", chat_id=chat_id))


@app.get("/chat")
def chat_page():
    chat_id = request.args.get("chat_id", type=int)

    if chat_id:
        saved_chat = get_chat(chat_id, owner())

        # Someone else's chat looks exactly like a missing chat.
        if not saved_chat:
            return "Conversation not found.", 404

        company = saved_chat["company"]
        role = saved_chat["role"]
        round_name = saved_chat["interview_round"]

    else:
        company, role, round_name = clean_interview_settings(
            request.args.get("company"),
            request.args.get("role"),
            request.args.get("round")
        )

        chat_id = create_chat(
            company,
            role,
            round_name,
            build_welcome(company, role, round_name),
            owner_id=owner()
        )

        return redirect(url_for("chat_page", chat_id=chat_id))

    return render_template(
        "chat.html",
        company=company,
        role=role,
        interview_round=round_name
    )


@app.get("/signup-html")
def signup():
    return render_template("signup.html")


# --------------------------------------------------
# SHARED (READ-ONLY) PAGE
# --------------------------------------------------

@app.get("/share/<token>")
def shared_chat(token):
    chat = get_shared_chat(token)

    # Unknown, never-shared and revoked links all give the same 404.
    if not chat:
        abort(404)

    messages = [
        {"role": item["role"], "content": item["content"]}
        for item in get_messages(chat["id"])
        if (item["content"] or "").strip()
    ]

    response = make_response(render_template(
        "share.html",
        chat=public_chat(chat),
        messages=messages
    ))

    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    response.headers["Referrer-Policy"] = "no-referrer"

    return response


# --------------------------------------------------
# CHAT APIs
# --------------------------------------------------

@app.get("/api/chats")
def api_chats():
    search = request.args.get("q", "").strip()[:100]

    chats = list_chats(owner(), search or None)

    return jsonify({"chats": [public_chat(chat) for chat in chats]})


@app.post("/api/chats")
def api_create_chat():
    data = request.get_json(silent=True) or {}

    company, role, round_name = clean_interview_settings(
        data.get("company"),
        data.get("role"),
        data.get("round")
    )

    welcome = setting(
        data.get("welcome"),
        build_welcome(company, role, round_name),
        5000
    )

    owner_id = owner()
    chat_id = create_chat(company, role, round_name, welcome, owner_id)

    logger.info(
        "New chat saved. Chat ID: %s | %s | %s | %s",
        chat_id, company, role, round_name
    )

    return jsonify({
        "chat": public_chat(get_chat(chat_id, owner_id)),
        "messages": get_messages(chat_id)
    }), 201


@app.get("/api/chats/<int:chat_id>")
def api_get_chat(chat_id):
    chat = get_chat(chat_id, owner())

    if not chat:
        return jsonify({"error": "Conversation not found."}), 404

    return jsonify({
        "chat": public_chat(chat),
        "messages": get_messages(chat_id)
    })


@app.patch("/api/chats/<int:chat_id>")
def api_update_chat(chat_id):
    data = request.get_json(silent=True) or {}
    changes = {}

    if "title" in data:
        title = " ".join(str(data["title"] or "").split())

        if not title:
            return jsonify({"error": "The title cannot be empty."}), 400

        if len(title) > 80:
            return jsonify({
                "error": "The title can have at most 80 characters."
            }), 400

        changes["title"] = title

    for field in ("pinned", "archived"):
        if field in data:
            if not isinstance(data[field], bool):
                return jsonify({
                    "error": f"'{field}' must be true or false."
                }), 400

            changes[field] = data[field]

    if not changes:
        return jsonify({"error": "Nothing to change."}), 400

    try:
        chat = update_chat(chat_id, owner(), **changes)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 409

    if not chat:
        return jsonify({"error": "Conversation not found."}), 404

    return jsonify({"chat": public_chat(chat)})


@app.delete("/api/chats/<int:chat_id>")
def api_delete_chat(chat_id):
    if not delete_chat(chat_id, owner()):
        return jsonify({"error": "Conversation not found."}), 404

    return jsonify({"success": True})


# ---- sharing ----

@app.get("/api/chats/<int:chat_id>/share")
def api_share_status(chat_id):
    chat = get_chat(chat_id, owner())

    if not chat:
        return jsonify({"error": "Conversation not found."}), 404

    return jsonify(share_info(chat))


@app.post("/api/chats/<int:chat_id>/share")
def api_share_enable(chat_id):
    data = request.get_json(silent=True) or {}

    # Chats stay private unless the user clearly confirms.
    if data.get("confirm") is not True:
        return jsonify({
            "error": "Please confirm that anyone with the link can read this conversation."
        }), 400

    chat = set_share(chat_id, owner(), True)

    if not chat:
        return jsonify({"error": "Conversation not found."}), 404

    return jsonify(share_info(chat))


@app.delete("/api/chats/<int:chat_id>/share")
def api_share_revoke(chat_id):
    chat = set_share(chat_id, owner(), False)

    if not chat:
        return jsonify({"error": "Conversation not found."}), 404

    return jsonify(share_info(chat))


# --------------------------------------------------
# ERROR HANDLING
# --------------------------------------------------

def friendly_error(exc):
    if isinstance(exc, sqlite3.Error):
        return "A database error occurred. Please try again."

    msg = str(exc).lower()

    # Only real rate-limit words are used. The word "rate" alone also
    # matches "generateContent", so it must not be used.
    if (
        "429" in msg
        or "resource_exhausted" in msg
        or "quota" in msg
        or "rate limit" in msg
        or "rate_limit" in msg
    ):
        return "Gemini request limit reached. Your message is saved. Please retry later."

    if "401" in msg or "403" in msg or "api key" in msg:
        return "Gemini authentication failed. Check your API key in .env."

    if "404" in msg or "not_found" in msg:
        return "The configured Gemini model is unavailable. Check your model configuration."

    if "503" in msg or "unavailable" in msg or "overloaded" in msg:
        return "Gemini is temporarily busy. Your message is saved. Please retry."

    if "timeout" in msg or "timed out" in msg:
        return "The AI request timed out. Your message is saved. Please retry."

    return "The AI could not finish this response. Your message is saved. Please retry."


# --------------------------------------------------
# STREAMING: ONE ANSWER AT A TIME PER CHAT
# --------------------------------------------------

class StreamCancelled(Exception):
    """The user pressed Stop, or a newer request took over this chat."""


ACTIVE_STREAMS = {}
ACTIVE_LOCK = threading.Lock()


def stream_is_busy(chat_id):
    with ACTIVE_LOCK:
        entry = ACTIVE_STREAMS.get(chat_id)

        if not entry or entry["cancelled"]:
            return False

        if time.monotonic() - entry["started"] > Config.STREAM_LOCK_SECONDS:
            ACTIVE_STREAMS.pop(chat_id, None)
            return False

        return True


def register_stream(chat_id):
    entry = {"started": time.monotonic(), "cancelled": False}

    with ACTIVE_LOCK:
        previous = ACTIVE_STREAMS.get(chat_id)

        if previous:
            previous["cancelled"] = True

        ACTIVE_STREAMS[chat_id] = entry

    return entry


def release_stream(chat_id, entry):
    with ACTIVE_LOCK:
        if ACTIVE_STREAMS.get(chat_id) is entry:
            ACTIVE_STREAMS.pop(chat_id, None)


def safe_update_message(message_id, text, status):
    """Save a message state without ever hiding the original error."""
    try:
        update_message(message_id, text, status)
    except Exception:
        logger.exception("Could not save message %s as %s", message_id, status)


def is_empty_unfinished_reply(item):
    """An assistant placeholder that never received any text."""
    return (
        item["role"] == "assistant"
        and item["status"] in ("streaming", "interrupted")
        and not (item["content"] or "").strip()
    )


def sse(event, payload):
    return (
        f"event: {event}\ndata: "
        + json.dumps(payload, ensure_ascii=False)
        + "\n\n"
    )


@app.post("/api/chats/<int:chat_id>/cancel")
def api_cancel_stream(chat_id):
    if not get_chat(chat_id, owner()):
        return jsonify({"error": "Conversation not found."}), 404

    with ACTIVE_LOCK:
        entry = ACTIVE_STREAMS.get(chat_id)

        if entry:
            entry["cancelled"] = True

    return jsonify({"success": True, "cancelled": bool(entry)})


@app.post("/api/chats/<int:chat_id>/messages/stream")
def stream_message(chat_id):
    request_started = time.perf_counter()

    chat = get_chat(chat_id, owner())

    if not chat:
        return jsonify({"error": "Conversation not found."}), 404

    data = request.get_json(silent=True) or {}

    message = str(data.get("message", "")).strip()
    retry = bool(data.get("retry", False))
    retry_message_id = data.get("message_id")

    if not message:
        return jsonify({"error": "Please enter your answer."}), 400

    if len(message) > 12000:
        return jsonify({
            "error": "Please shorten your message. Maximum 12,000 characters."
        }), 400

    # A second answer must not start while the first is still being written.
    if stream_is_busy(chat_id):
        return jsonify({
            "error": "An answer is still being generated for this interview. "
                     "Wait for it to finish or press Stop."
        }), 409

    # One read of the history. The new answer is added to it in memory.
    all_messages = get_messages(chat_id)

    if retry and retry_message_id:
        matched = next(
            (
                item for item in all_messages
                if item["id"] == retry_message_id
                and item["role"] == "user"
                and item["content"] == message
            ),
            None
        )

        if not matched:
            return jsonify({"error": "The message to retry was not found."}), 404

        user_message_id = retry_message_id

    else:
        retry = False

        # Save the user message immediately, before calling Gemini.
        user_message_id = save_message(chat_id, "user", message, "complete")

        all_messages.append({
            "id": user_message_id,
            "role": "user",
            "content": message,
            "status": "complete"
        })

        logger.info("User message saved. Message ID: %s", user_message_id)

    # Remove incomplete assistant placeholders from model context.
    usable = [
        item for item in all_messages
        if not is_empty_unfinished_reply(item)
    ]

    # When retrying, ignore any half-finished reply that followed the
    # message, so the AI does not see its own broken answer.
    if retry:
        usable = [
            item for item in usable
            if not (
                item["role"] == "assistant"
                and item["status"] == "interrupted"
                and item["id"] > user_message_id
            )
        ]

    # The candidate's first answer (name, background) is always passed on.
    first_user = next(
        (item for item in usable if item["role"] == "user"),
        None
    )

    candidate_intro = None

    if first_user and first_user["id"] != user_message_id:
        candidate_intro = first_user["content"]

    questions_asked = sum(
        1 for item in usable
        if item["role"] == "assistant" and (item["content"] or "").strip()
    )

    # One place limits the history (HISTORY_MESSAGES in config.py).
    history = usable[-Config.HISTORY_MESSAGES:]

    # Do not pass the latest answer twice.
    if history and history[-1]["role"] == "user":
        model_history = history[:-1]
    else:
        model_history = history

    company = chat["company"]
    role = chat["role"]
    round_name = chat["interview_round"]

    logger.info(
        "Gemini context -> chat %s | company=%s | role=%s | round=%s",
        chat_id, company, role, round_name
    )

    def generate():
        entry = register_stream(chat_id)

        assistant_id = None
        parts = []
        finished = False
        first_token_ms = None
        meta = {}
        reply = None

        try:
            # Save placeholder before contacting Gemini.
            assistant_id = save_message(chat_id, "assistant", "", "streaming")

            # The browser learns the saved message id so it can retry
            # the same message without saving it twice.
            yield sse("start", {"user_message_id": user_message_id})

            reply = stream_interview_reply(
                company,
                role,
                round_name,
                model_history,
                message,
                candidate_intro=candidate_intro,
                questions_asked=questions_asked,
                meta=meta
            )

            for piece in reply:
                if entry["cancelled"]:
                    raise StreamCancelled()

                if not piece:
                    continue

                if first_token_ms is None:
                    first_token_ms = int(
                        (time.perf_counter() - request_started) * 1000
                    )

                parts.append(piece)

                yield sse("chunk", {"text": piece})

            final_text = "".join(parts).strip()

            if not final_text:
                raise RuntimeError("Gemini returned an empty response.")

            update_message(assistant_id, final_text, "complete")

            finished = True

            total_ms = int((time.perf_counter() - request_started) * 1000)

            logger.info(
                "Latency chat=%s model=%s first_token=%sms total=%sms chars=%s",
                chat_id, meta.get("model"), first_token_ms, total_ms,
                len(final_text)
            )

            yield sse("done", {
                "message_id": assistant_id,
                "ttft_ms": first_token_ms,
                "total_ms": total_ms,
                "model": meta.get("model")
            })

        except GeneratorExit:
            # The browser closed the connection (Stop, closed tab, timeout).
            # Keep what was received so the history is never corrupted.
            if assistant_id is not None and not finished:
                safe_update_message(
                    assistant_id, "".join(parts).strip(), "interrupted"
                )

            raise

        except StreamCancelled:
            logger.info("Stream cancelled for chat %s", chat_id)

            safe_update_message(
                assistant_id, "".join(parts).strip(), "interrupted"
            )

        except Exception as exc:
            logger.exception("Gemini failed for chat %s", chat_id)

            if assistant_id is not None:
                safe_update_message(
                    assistant_id, "".join(parts).strip(), "interrupted"
                )

            yield sse("error", {"error": friendly_error(exc)})

        finally:
            if reply is not None and hasattr(reply, "close"):
                try:
                    reply.close()
                except Exception:
                    pass

            release_stream(chat_id, entry)

    return Response(
        stream_with_context(generate()),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no"
        }
    )


# --------------------------------------------------
# GENERAL ERROR HANDLERS
# --------------------------------------------------

@app.errorhandler(sqlite3.Error)
def database_error(error):
    logger.exception("Database error: %s", error)

    if request.path.startswith("/api/"):
        return jsonify({
            "error": "A database error occurred. Please try again."
        }), 500

    return "A database error occurred.", 500


@app.errorhandler(500)
def server_error(error):
    logger.exception("Unexpected server error: %s", error)

    if request.path.startswith("/api/"):
        return jsonify({
            "error": "An unexpected server error occurred."
        }), 500

    return "An unexpected server error occurred.", 500


if __name__ == "__main__":
    app.run(
        host="127.0.0.1",
        port=5000,
        debug=app.config["DEBUG"],
        threaded=True
    )