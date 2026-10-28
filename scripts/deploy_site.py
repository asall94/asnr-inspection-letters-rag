"""Recruiter landing page: renders site/index.html with the Foundry URL and publishes it as an Azure Blob static website.

The Foundry URL (project identifiers, optional tenant) comes from FOUNDRY_PLAYGROUND_URL in .env: a static page cannot read
environment variables, so the value is injected here at publication time and stays out of the repository.

Usage:
    python scripts/deploy_site.py              # create the storage account if needed, publish the page, print the address
    python scripts/deploy_site.py --teardown   # delete the storage account
"""
from __future__ import annotations

import argparse
import hashlib
import html
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from asnr_rag.config import ROOT, env  # noqa: E402

TEMPLATE = ROOT / "site" / "index.html"
PLACEHOLDER = "__FOUNDRY_URL__"
PORTAL_HOST = "ai.azure.com"
PREFERRED_NAME = "asnrrag"  # https://asnrrag.<zone>.web.core.windows.net ; a hashed name is the fallback when it is taken
UPLOAD_ATTEMPTS = 8  # a fresh role assignment takes a few minutes to apply


def render(template: str, url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname != PORTAL_HOST:
        raise ValueError(f"FOUNDRY_PLAYGROUND_URL must be an https://{PORTAL_HOST}/ address")
    return template.replace(PLACEHOLDER, html.escape(url, quote=True))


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


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--teardown", action="store_true")
    args = ap.parse_args()

    rg = f"rg-asnr-rag-{env('AZURE_ENV_NAME')}"
    name = site_account(rg)
    if args.teardown:
        az("storage", "account", "delete", "-g", rg, "-n", name, "--yes")
        print(f"deleted {name}")
        return

    page = render(TEMPLATE.read_text(encoding="utf-8"), env("FOUNDRY_PLAYGROUND_URL"))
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
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "index.html"
        target.write_text(page, encoding="utf-8")
        for attempt in range(1, UPLOAD_ATTEMPTS + 1):
            out = subprocess.run(
                ["az", "storage", "blob", "upload", "--account-name", name, "-c", "$web", "-f", str(target), "-n", "index.html",
                 "--content-type", "text/html; charset=utf-8", "--overwrite", "--auth-mode", "login", "-o", "none"],
                capture_output=True, text=True, encoding="utf-8", shell=sys.platform == "win32")
            if out.returncode == 0:
                break
            if attempt == UPLOAD_ATTEMPTS:
                sys.exit(f"upload failed: {out.stderr.strip()[:400]}")
            time.sleep(30)
    print("page:", az("storage", "account", "show", "-g", rg, "-n", name, "--query", "primaryEndpoints.web"))


if __name__ == "__main__":
    main()
