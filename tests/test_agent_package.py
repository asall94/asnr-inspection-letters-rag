"""Hosted-agent package: reproducible zip, runtime dependencies kept to the serving stack, pins aligned with the project."""
from __future__ import annotations

import importlib.util
import subprocess
import sys
import zipfile
from io import BytesIO
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _deploy_module():
    spec = importlib.util.spec_from_file_location("deploy_agent", ROOT / "scripts" / "deploy_agent.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _pins(path: Path) -> dict[str, str]:
    return dict(line.strip().split("==") for line in path.read_text(encoding="utf-8").splitlines() if "==" in line)


def test_zip_is_reproducible_and_complete():
    deploy = _deploy_module()
    first, second = deploy.build_zip(), deploy.build_zip()
    assert first == second
    names = set(zipfile.ZipFile(BytesIO(first)).namelist())
    assert {"main.py", "requirements.txt", "config/settings.yaml"} <= names
    assert {f"src/asnr_rag/{m}.py" for m in ("pipeline", "crag", "retrieval", "llm", "embeddings", "config", "index", "refs", "prompts")} <= names
    assert not any("__pycache__" in n or n.endswith(".pyc") for n in names)


def test_runtime_does_not_import_the_pdf_stack():
    code = "import sys; sys.path.insert(0, 'src'); import asnr_rag.pipeline; bad = {'fitz', 'pymupdf', 'bs4'} & set(sys.modules); assert not bad, bad"
    done = subprocess.run([sys.executable, "-W", "ignore", "-c", code], cwd=ROOT, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr


def test_agent_requirements_match_project_pins():
    project, agent = _pins(ROOT / "requirements.txt"), _pins(ROOT / "agent" / "requirements.txt")
    assert agent and all(project.get(name) == version for name, version in agent.items())


def test_agent_server_core_is_pinned_next_to_its_responses_package():
    # the remote build resolves unpinned dependencies at deployment time: an unpinned core once broke the container start
    assert {"azure-ai-agentserver-core", "azure-ai-agentserver-responses"} <= set(_pins(ROOT / "agent" / "requirements.txt"))
