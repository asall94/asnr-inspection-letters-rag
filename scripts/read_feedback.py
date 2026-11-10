"""Print the latest thumbs collected by the public page: counts per day, rating and kind (sourced answer or refusal).

Usage:
    python scripts/read_feedback.py

Reads the function's Azure Table with your own Azure login (the deployment grants you "Storage Table Data Contributor" on the
function's storage account). A random response ID keeps the latest rating replaceable; no question or answer text or IP address
is stored with the feedback.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from azure.data.tables import TableClient  # noqa: E402
from azure.identity import DefaultAzureCredential  # noqa: E402

from asnr_rag.config import env  # noqa: E402
from asnr_rag.public_demo import FEEDBACK_PARTITION, plural, summarize_feedback  # noqa: E402
from deploy_site import az  # noqa: E402

TABLE = "demo"
KIND_LABEL = {"answer": "réponses sourcées", "refusal": "refus"}


def line(counts: dict[str, int]) -> str:
    return f"{plural(counts['up'], 'pouce haut', 'pouces hauts')}, {plural(counts['down'], 'pouce bas', 'pouces bas')}"


def main() -> None:
    rg = f"rg-asnr-rag-{env('AZURE_ENV_NAME')}"
    storage = az("storage", "account", "list", "-g", rg, "--query", "[?tags.purpose=='public-api-storage'].name | [0]", check=False)
    if not storage or storage == "None":
        sys.exit("no public API storage account: run python scripts/deploy_public_api.py first")
    table = TableClient(endpoint=f"https://{storage}.table.core.windows.net", table_name=TABLE, credential=DefaultAzureCredential())
    report = summarize_feedback(table.query_entities(f"PartitionKey eq '{FEEDBACK_PARTITION}'"))
    print(f"total : {line(report['total'])}")
    for kind, label in KIND_LABEL.items():
        print(f"  {label} : {line(report['by_kind'][kind])}")
    for day, counts in report["by_day"].items():
        print(f"{day} : {line(counts)}")
    if not report["by_day"]:
        print("aucun avis pour le moment")


if __name__ == "__main__":
    main()
