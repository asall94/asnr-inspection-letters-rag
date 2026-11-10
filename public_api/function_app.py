"""Azure Function: public gate in front of the Foundry hosted agent (logic and caps in asnr_rag/public_demo.py).

POST /api/ask      {"question": "..."}      -> answer from the hosted agent, within the per-visitor daily cap
GET  /api/status                            -> what remains for this visitor (the page uses it to open or close the live box)
GET  /api/source?letter=...&item=...        -> the cited passages themselves (never the whole letter), for the page's pop-up
POST /api/feedback {"rating", "kind", "feedback_id"} -> saves this response's latest thumb (no question or answer text)
"""
import json
import logging
import os
import threading
from collections import OrderedDict
from pathlib import Path

import azure.functions as func

from asnr_rag.public_demo import (
    TableCounters, azure_search, client_ip, handle_ask, handle_feedback, handle_source, load_limits, public_status, today,
    unavailable_reply, visitor_key,
)

app = func.FunctionApp(http_auth_level=func.AuthLevel.ANONYMOUS)
_lock = threading.RLock()  # re-entrant: the builders below create the shared credential while holding it
_cache: dict = {}
_sources: "OrderedDict[tuple, list]" = OrderedDict()
SOURCE_CACHE_SIZE = 256
AGENT_TIMEOUT_SECONDS = 110.0  # cold start of the agent compute included (about 15 s observed)
DOC_URLS_FILE = Path(__file__).with_name("doc_urls.json")


def _credential():
    from azure.identity import DefaultAzureCredential

    with _lock:
        return _cache.setdefault("credential", DefaultAzureCredential())  # managed identity of the function app


def counters() -> TableCounters:
    from azure.data.tables import TableClient

    with _lock:
        if "counters" not in _cache:
            _cache["counters"] = TableCounters(TableClient(
                endpoint=os.environ["PUBLIC_TABLE_ENDPOINT"], table_name=os.environ.get("PUBLIC_TABLE_NAME", "demo"),
                credential=_credential()))
        return _cache["counters"]


def ask_agent(question: str) -> str:
    from azure.ai.projects import AIProjectClient

    with _lock:
        if "agent" not in _cache:
            project = AIProjectClient(endpoint=os.environ["FOUNDRY_PROJECT_ENDPOINT"], credential=_credential())
            _cache["agent"] = project.get_openai_client(agent_name=os.environ["PUBLIC_AGENT_NAME"]).with_options(
                timeout=AGENT_TIMEOUT_SECONDS, max_retries=0)
        agent = _cache["agent"]
    return agent.responses.create(input=question).output_text


def search_sources(flt: str) -> list:
    """Filter-only lookup on the letters index, memoised: the index only changes when it is rebuilt."""
    with _lock:
        if "search" not in _cache:
            _cache["search"] = azure_search(os.environ["AZURE_SEARCH_ENDPOINT"], os.environ.get("PUBLIC_INDEX_NAME", "asnr-letters-request"),
                                            _credential())
        search = _cache["search"]
        if flt in _sources:
            _sources.move_to_end(flt)
            return _sources[flt]
    rows = search(flt)
    with _lock:
        _sources[flt] = rows
        while len(_sources) > SOURCE_CACHE_SIZE:
            _sources.popitem(last=False)
    return rows


def doc_urls() -> dict:
    with _lock:
        if "doc_urls" not in _cache:
            _cache["doc_urls"] = json.loads(DOC_URLS_FILE.read_text(encoding="utf-8")) if DOC_URLS_FILE.exists() else {}
        return _cache["doc_urls"]


def _visitor(req: func.HttpRequest, day: str) -> str:
    return visitor_key(client_ip(req.headers.get("X-Forwarded-For")), day, os.environ["PUBLIC_HASH_SALT"])


def _respond(reply) -> func.HttpResponse:
    return func.HttpResponse(json.dumps(reply.body, ensure_ascii=False), status_code=reply.status, mimetype="application/json",
                             headers={"Cache-Control": "no-store"})


@app.route(route="ask", methods=["POST"])
def ask(req: func.HttpRequest) -> func.HttpResponse:
    limits, day = load_limits(os.environ), today()
    try:
        reply = handle_ask(req.get_body(), limits, counters(), _visitor(req, day), day, ask_agent)
    except Exception:  # storage or configuration failure: the page falls back to its recorded examples
        logging.exception("ask failed")
        reply = unavailable_reply(limits)
    logging.info("ask status=%s outcome=%s", reply.status, reply.body.get("status"))
    return _respond(reply)


@app.route(route="status", methods=["GET"])
def status(req: func.HttpRequest) -> func.HttpResponse:
    limits, day = load_limits(os.environ), today()
    try:
        reply = public_status(limits, counters(), _visitor(req, day), day)
    except Exception:
        logging.exception("status failed")
        reply = unavailable_reply(limits)
    return _respond(reply)


@app.route(route="feedback", methods=["POST"])
def feedback(req: func.HttpRequest) -> func.HttpResponse:
    limits, day = load_limits(os.environ), today()
    try:
        reply = handle_feedback(req.get_body(), limits, counters(), _visitor(req, day), day)
    except Exception:
        logging.exception("feedback failed")
        reply = unavailable_reply(limits)
    return _respond(reply)


@app.route(route="source", methods=["GET"])
def source(req: func.HttpRequest) -> func.HttpResponse:
    limits, day = load_limits(os.environ), today()
    try:
        reply = handle_source(req.params.get("letter", ""), req.params.get("item", ""), limits, counters(), _visitor(req, day), day,
                              search_sources, doc_urls())
    except Exception:
        logging.exception("source failed")
        reply = unavailable_reply(limits)
    return _respond(reply)
