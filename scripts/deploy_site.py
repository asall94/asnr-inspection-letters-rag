"""Public page: renders site/index.html (chat box, recorded examples, invitation link) and publishes it as an Azure Blob static website.

Six values are injected at publication time (a static page cannot read environment variables); the first stays out of the repository:
- FOUNDRY_PLAYGROUND_URL from .env: the invitation link to the agent in Foundry (project identifiers, tenant);
- the address of the public API (Function App tagged purpose=public-api), when it exists: without it the page shows the examples only;
- site/examples.json: recorded answers (scripts/build_demo_examples.py);
- the header facts (number of letters, years, last inspection), read from data/corpus.csv;
- site/glossary.json: acronyms defined by the letters (scripts/build_glossary.py);
- site/evaluation.json: the measured quality (scripts/build_evaluation_panel.py).

Usage:
    python scripts/deploy_site.py              # create the storage account if needed, publish the page, print the address
    python scripts/deploy_site.py --teardown   # delete the storage account
"""
from __future__ import annotations

import argparse
import base64
import csv
import hashlib
import html
import json
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from asnr_rag.config import ROOT, env  # noqa: E402

TEMPLATE = ROOT / "site" / "index.html"
EXAMPLES = ROOT / "site" / "examples.json"
GLOSSARY = ROOT / "site" / "glossary.json"
EVALUATION = ROOT / "site" / "evaluation.json"
MANIFEST = ROOT / "data" / "corpus.csv"
PLACEHOLDER = "__FOUNDRY_URL__"
PORTAL_HOST = "ai.azure.com"
API_SUFFIX = ".azurewebsites.net"
PREFERRED_NAME = "asnrragazurefoundry"  # https://asnrragazurefoundry.<zone>.web.core.windows.net ; a hashed name is the fallback when it is taken
OLD_NAMES = ["asnrrag"]  # retired account names: torn down once the preferred name is confirmed live
UPLOAD_ATTEMPTS = 8  # a fresh role assignment takes a few minutes to apply
_SCRIPT = re.compile(r"<script>(.*?)</script>", re.S)
_DATE = re.compile(r"\d{2}/\d{2}/\d{4}")


def api_origin(api_url: str) -> str:
    """https://<app>.azurewebsites.net, or "" when there is no public API."""
    if not api_url:
        return ""
    parsed = urlparse(api_url)
    if parsed.scheme != "https" or not (parsed.hostname or "").endswith(API_SUFFIX) or parsed.path not in ("", "/") or parsed.query:
        raise ValueError(f"the public API must be an https://<app>{API_SUFFIX} address")
    return f"https://{parsed.hostname}"


def render(template: str, foundry_url: str, api_url: str = "", demo_data: dict | None = None) -> str:
    """Inject the three values; the Content-Security-Policy allows exactly the inline script (SHA-256) and the API origin."""
    parsed = urlparse(foundry_url)
    if parsed.scheme != "https" or parsed.hostname != PORTAL_HOST:
        raise ValueError(f"FOUNDRY_PLAYGROUND_URL must be an https://{PORTAL_HOST}/ address")
    origin = api_origin(api_url)
    page = (template.replace(PLACEHOLDER, html.escape(foundry_url, quote=True))
            .replace("__CONNECT_SRC__", origin or "'none'")
            .replace("__API_URL_JSON__", json.dumps(origin)))
    script = _SCRIPT.search(page).group(1)
    digest = base64.b64encode(hashlib.sha256(script.encode("utf-8")).digest()).decode()
    page = page.replace("'sha256-__CSP_HASH__'", f"'sha256-{digest}'", 1)
    data = json.dumps(demo_data or {"examples": []}, ensure_ascii=False).replace("<", "\\u003c")  # data block: never closes the tag
    return page.replace("__EXAMPLES_JSON__", data, 1)


def load_demo_data(path: Path = EXAMPLES) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"examples": []}


def corpus_stats(path: Path = MANIFEST) -> dict:
    """Facts for the page header, read from the corpus manifest: distinct letter numbers and the span of the inspections."""
    with path.open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    dates = [datetime.strptime(d, "%d/%m/%Y") for r in rows for d in _DATE.findall(r["inspection_date"])]
    if not rows or not dates:
        return {}
    return {"letters": len({r["letter_ref"] for r in rows}), "from_year": min(dates).year, "to_year": max(dates).year,
            "last_inspection": max(dates).strftime("%d/%m/%Y")}


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def page_data() -> dict:
    """Everything the page shows besides its code: recorded examples, header facts, glossary, measured quality."""
    data = load_demo_data()
    return data | {"corpus": corpus_stats(), "glossary": load_json(GLOSSARY), "evaluation": load_json(EVALUATION)}


def account_name(subscription_id: str, rg: str) -> str:
    """Globally unique, 3-24 lowercase alphanumerics, stable for a subscription and resource group."""
    return "stasnrrag" + hashlib.sha1(f"{subscription_id}/{rg}".encode()).hexdigest()[:12]


def candidate_names(subscription_id: str, rg: str) -> list[str]:
    return [PREFERRED_NAME, account_name(subscription_id, rg)]


def az(*args: str, check: bool = True) -> str:
    result = subprocess.run(["az", *args, "-o", "tsv"], capture_output=True, text=True, encoding="utf-8", shell=sys.platform == "win32")
    if check and result.returncode:
        sys.exit(f"az {' '.join(args[:3])} failed: {result.stderr.strip()[:400]}")
    return result.stdout.strip()


def site_account(rg: str) -> str:
    """The storage account of the site: the one tagged purpose=site in the resource group, else the first free candidate."""
    existing = az("storage", "account", "list", "-g", rg, "--query", "[?tags.purpose=='site'].name | [0]", check=False)
    if existing and existing != "None":
        return existing
    for name in candidate_names(az("account", "show", "--query", "id"), rg):
        if az("storage", "account", "check-name", "--name", name, "--query", "nameAvailable") == "true":
            return name
    sys.exit("no free storage account name for the site")


def ensure_site_account(rg: str) -> str:
    """Create the Entra-only storage account with its static website when missing; return its name."""
    name = site_account(rg)
    if not az("storage", "account", "show", "-g", rg, "-n", name, "--query", "id", check=False):
        az("storage", "account", "create", "-g", rg, "-n", name, "--sku", "Standard_LRS", "--kind", "StorageV2",
           "--allow-shared-key-access", "false", "--allow-blob-public-access", "false", "--min-tls-version", "TLS1_2",
           "--tags", "purpose=site")
        print(f"created {name}")
    scope = az("storage", "account", "show", "-g", rg, "-n", name, "--query", "id")
    me = az("ad", "signed-in-user", "show", "--query", "id")
    if not az("role", "assignment", "list", "--assignee", me, "--scope", scope, "--role", "Storage Blob Data Contributor", "--query", "[0].id"):
        az("role", "assignment", "create", "--assignee-object-id", me, "--assignee-principal-type", "User",
           "--role", "Storage Blob Data Contributor", "--scope", scope)
    az("storage", "blob", "service-properties", "update", "--account-name", name, "--static-website",
       "--index-document", "index.html", "--404-document", "index.html", "--auth-mode", "login")
    return name


def site_origin(rg: str, name: str) -> str:
    return az("storage", "account", "show", "-g", rg, "-n", name, "--query", "primaryEndpoints.web").rstrip("/")


def public_api_url(rg: str) -> str:
    app = az("functionapp", "list", "-g", rg, "--query", "[?tags.purpose=='public-api'].name | [0]", check=False)
    if not app or app == "None":
        return ""
    host = az("functionapp", "show", "-g", rg, "-n", app, "--query", "properties.defaultHostName", check=False)
    return f"https://{host}" if host and host != "None" else ""


def publish_page(name: str, page: str) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "index.html"
        target.write_bytes(page.encode("utf-8"))  # bytes, not write_text: Windows would turn LF into CRLF inside the hashed script
        for attempt in range(1, UPLOAD_ATTEMPTS + 1):
            out = subprocess.run(
                ["az", "storage", "blob", "upload", "--account-name", name, "-c", "$web", "-f", str(target), "-n", "index.html",
                 "--content-type", "text/html; charset=utf-8", "--overwrite", "--auth-mode", "login", "-o", "none"],
                capture_output=True, text=True, encoding="utf-8", shell=sys.platform == "win32")
            if out.returncode == 0:
                return
            if attempt == UPLOAD_ATTEMPTS:
                sys.exit(f"upload failed: {out.stderr.strip()[:400]}")
            time.sleep(30)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--teardown", action="store_true")
    args = ap.parse_args()

    rg = f"rg-asnr-rag-{env('AZURE_ENV_NAME')}"
    if args.teardown:
        name = site_account(rg)
        az("storage", "account", "delete", "-g", rg, "-n", name, "--yes")
        print(f"deleted {name}")
        return

    name = ensure_site_account(rg)
    api = public_api_url(rg)
    page = render(TEMPLATE.read_text(encoding="utf-8"), env("FOUNDRY_PLAYGROUND_URL"), api, page_data())
    publish_page(name, page)
    print("page:", site_origin(rg, name) + "/", "| live API:", api or "none (examples only)")


if __name__ == "__main__":
    main()
