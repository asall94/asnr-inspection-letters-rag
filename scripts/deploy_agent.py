"""Package the RAG pipeline as a Foundry hosted agent (Responses protocol) and deploy it from source.

Usage (venv with azure-ai-projects, see requirements.txt):
    python scripts/deploy_agent.py --zip-only     # build agent-code.zip and print its SHA-256
    python scripts/deploy_agent.py                # create a version, wait for 'active', grant roles, smoke test

The agent name is asnr-rag-<AZURE_ENV_NAME> (asnr-rag-dev, asnr-rag-prod); endpoints come from .env.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import os
import subprocess
import sys
import time
import zipfile
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from asnr_rag.config import env  # noqa: E402

RUNTIME = "python_3_13"
ROLES = (  # least privilege for the agent identity: query the index, call the models, publish its own traces
    ("Search Index Data Reader", "search"),
    ("Cognitive Services OpenAI User", "foundry"),
    ("Monitoring Metrics Publisher", "appinsights"),
)
SMOKE_QUESTION = "Que demande l'ASNR dans la demande II.2 de la lettre INSSN-DEP-2025-0363 ?"


def build_zip() -> bytes:
    """Reproducible package: flat zip with main.py, requirements.txt, src/asnr_rag/ and config/settings.yaml."""
    files = {"main.py": ROOT / "agent" / "main.py", "requirements.txt": ROOT / "agent" / "requirements.txt",
             "config/settings.yaml": ROOT / "config" / "settings.yaml"}
    files |= {f"src/asnr_rag/{p.name}": p for p in (ROOT / "src" / "asnr_rag").glob("*.py")}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name in sorted(files):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type, info.external_attr = zipfile.ZIP_DEFLATED, 0o644 << 16
            z.writestr(info, files[name].read_bytes())
    return buf.getvalue()


def az(*args: str) -> str:
    out = subprocess.run(["az", *args, "-o", "tsv"], capture_output=True, text=True, shell=os.name == "nt")
    if out.returncode:
        raise RuntimeError(out.stderr.strip())
    return out.stdout.strip()


def resource_ids(rg: str) -> dict[str, str]:
    search = urlparse(env("AZURE_SEARCH_ENDPOINT")).hostname.split(".")[0]
    foundry = urlparse(env("FOUNDRY_OPENAI_ENDPOINT")).hostname.split(".")[0]
    return {
        "search": az("search", "service", "show", "-g", rg, "-n", search, "--query", "id"),
        "foundry": az("cognitiveservices", "account", "show", "-g", rg, "-n", foundry, "--query", "id"),
        "appinsights": az("resource", "list", "-g", rg, "--resource-type", "Microsoft.Insights/components", "--query", "[0].id"),
    }


def grant_roles(principal_id: str, rg: str) -> None:
    ids = resource_ids(rg)
    for role, target in ROLES:
        az("role", "assignment", "create", "--assignee-object-id", principal_id, "--assignee-principal-type",
           "ServicePrincipal", "--role", role, "--scope", ids[target])
        print(f"role: {role} -> {target}")


def principal_of(version) -> str:
    for key in ("instance_identity", "agent_identity", "identity"):
        ident = version.get(key) if hasattr(version, "get") else None
        if ident and ident.get("principal_id"):
            return ident["principal_id"]
    raise RuntimeError(f"agent identity not found in the version payload: {list(version)}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--zip-only", action="store_true")
    ap.add_argument("--skip-roles", action="store_true")
    args = ap.parse_args()

    package = build_zip()
    sha = hashlib.sha256(package).hexdigest()
    print(f"package: {len(package) / 1024:.0f} KB, sha256 {sha[:16]}…")
    if args.zip_only:
        (ROOT / "agent-code.zip").write_bytes(package)
        return

    from azure.ai.projects import AIProjectClient
    from azure.ai.projects.models import CodeConfiguration, HostedAgentDefinition, ProtocolVersionRecord
    from azure.identity import DefaultAzureCredential

    environment = env("AZURE_ENV_NAME")
    name, rg = f"asnr-rag-{environment}", f"rg-asnr-rag-{environment}"
    project = AIProjectClient(endpoint=env("FOUNDRY_PROJECT_ENDPOINT"), credential=DefaultAzureCredential(), allow_preview=True)

    created = project.agents.create_version_from_code(
        agent_name=name,
        definition=HostedAgentDefinition(
            cpu="1",
            memory="2Gi",
            code_configuration=CodeConfiguration(runtime=RUNTIME, entry_point=["python", "main.py"], dependency_resolution="remote_build"),
            protocol_versions=[ProtocolVersionRecord(protocol="responses", version="2.0.0")],
            environment_variables={
                "AZURE_ENV_NAME": environment,
                "AZURE_SEARCH_ENDPOINT": env("AZURE_SEARCH_ENDPOINT"),
                "FOUNDRY_OPENAI_ENDPOINT": env("FOUNDRY_OPENAI_ENDPOINT"),
                # Traces (rag.question > rag.retrieve/grade/rewrite/generate) go to the project's Application Insights,
                # exported with the agent identity (Entra) instead of the instrumentation key alone.
                "APPLICATIONINSIGHTS_CONNECTION_STRING": project.telemetry.get_application_insights_connection_string(),
                "APPLICATIONINSIGHTS_AUTH_MODE": "entra",
            },
        ),
        code=("agent-code.zip", package, "application/zip"),
        code_zip_sha256=sha,
        description="Nuclear Regulatory Agent : agent d'intelligence réglementaire sur les lettres de suite d'inspection de l'ASNR, "
                    "avec recherche hybride, CRAG et citations exactes.",
    )
    print(f"version {created.version} created; waiting for 'active'")

    deadline = time.time() + 20 * 60
    while True:
        version = project.agents.get_version(agent_name=name, agent_version=created.version)
        status = version["status"]
        print(f"  status: {status}")
        if status == "active":
            break
        if status == "failed" or time.time() > deadline:
            raise RuntimeError(f"deployment {status}: {version.get('error')}")
        time.sleep(10)

    if not args.skip_roles:
        grant_roles(principal_of(version), rg)

    client = project.get_openai_client(agent_name=name)
    for attempt in range(1, 11):  # role assignments take up to a few minutes to apply
        try:
            start = time.perf_counter()
            response = client.responses.create(input=SMOKE_QUESTION)
            print(f"\n{response.output_text}\n({time.perf_counter() - start:.1f} s)")
            return
        except Exception as exc:
            print(f"  smoke test {attempt}/10: {str(exc)[:160]}")
            time.sleep(30)
    sys.exit("smoke test failed: see the agent logs in the Foundry portal")


if __name__ == "__main__":
    main()
