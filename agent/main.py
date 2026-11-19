"""Foundry hosted agent: Responses endpoint in front of the RAG pipeline (hybrid retrieval, CRAG, cited answers).

Layout once packaged (scripts/deploy_agent.py): main.py, requirements.txt, src/asnr_rag/, config/settings.yaml.
"""
import asyncio
import logging
import sys
import threading
from pathlib import Path

_HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(next(p / "src" for p in (_HERE, _HERE.parent) if (p / "src" / "asnr_rag").is_dir())))

from azure.ai.agentserver.responses import ResponsesAgentServerHost, TextResponse  # noqa: E402

from asnr_rag.pipeline import RagPipeline  # noqa: E402

GREETING = "Posez une question sur les lettres de suite d'inspection de l'ASNR (Autorité de Sûreté Nucléaire et de Radioprotection)."
log = logging.getLogger("asnr_rag.agent")
app = ResponsesAgentServerHost()
_lock = threading.Lock()
_pipeline: RagPipeline | None = None


def get_pipeline() -> RagPipeline:
    global _pipeline
    with _lock:
        if _pipeline is None:
            _pipeline = RagPipeline()
            _pipeline.warm_up()
        return _pipeline


def _warm_up_in_background() -> None:
    try:
        get_pipeline()
    except Exception:  # the first request retries and reports the error to the caller
        log.exception("warm-up failed")


@app.response_handler
async def handle(request, context, cancellation_signal: asyncio.Event):
    question = (await context.get_input_text()).strip()
    if not question:
        return TextResponse(context, request, text=GREETING)
    answer = await asyncio.to_thread(lambda: get_pipeline().ask(question))
    return TextResponse(context, request, text=answer.text)


if __name__ == "__main__":
    threading.Thread(target=_warm_up_in_background, daemon=True).start()
    app.run()
