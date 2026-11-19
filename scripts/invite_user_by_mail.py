"""Invite a named user by email: Entra guest invitation with the Playground link and the Foundry User role on the project.

Usage:
    python scripts/invite_user_by_mail.py person@example.com

The invitation e-mail carries the Playground link; after accepting, the guest lands on it. The guest signs in with a Microsoft
account or, for any other address (Gmail included), with a one-time code sent to that address.
The signed-in deployer needs the right to invite guests (default tenant policy) and to assign roles on the project.
"""
from __future__ import annotations

import argparse
import json
import locale
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from asnr_rag.config import env  # noqa: E402

INVITATIONS = "https://graph.microsoft.com/v1.0/invitations"
ROLE = "Foundry User"
EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")


def _decode_cli_output(output: bytes | None, stream: str) -> str:
    if output is None:
        raise RuntimeError(f"Azure CLI did not capture {stream}")
    try:
        return output.decode("utf-8-sig")
    except UnicodeDecodeError as utf8_error:
        encodings = [locale.getpreferredencoding(False)]
        if os.name == "nt":
            encodings.append("mbcs")
        for encoding in dict.fromkeys(encodings):
            try:
                return output.decode(encoding)
            except (LookupError, UnicodeDecodeError):
                continue
        raise RuntimeError(f"Azure CLI {stream} is not valid UTF-8 or the current Windows code page") from utf8_error


def az(*args: str) -> str:
    result = subprocess.run(["az", *args], capture_output=True, shell=sys.platform == "win32")
    stdout = _decode_cli_output(result.stdout, "stdout")
    stderr = _decode_cli_output(result.stderr, "stderr")
    if result.returncode:
        sys.exit(f"az {' '.join(args[:3])} failed: {stderr.strip()[:400]}")
    return stdout.strip()


def project_scope(environment: str) -> str:
    """Resource ID of the Foundry project created by infra/main.tf."""
    subscription = az("account", "show", "--query", "id", "-o", "tsv")
    return (f"/subscriptions/{subscription}/resourceGroups/rg-asnr-rag-{environment}/providers/Microsoft.CognitiveServices/"
            f"accounts/foundry-asnr-rag-{environment}/projects/asnr-rag-{environment}")


def invitation_body(email: str, playground: str) -> dict:
    """Entra B2B invitation: the standard invitation link redirects the guest to the Playground after redemption."""
    message = ("Bonjour,\n\nVotre invitation donne accès à Nuclear Regulatory Agent, un agent d'intelligence réglementaire "
               "consacré aux lettres de suite d'inspection de l'ASNR (Autorité de Sûreté Nucléaire et de Radioprotection).\n\nAcceptez l'invitation avec le bouton proposé pour utiliser la solution.")
    return {"invitedUserEmailAddress": email, "inviteRedirectUrl": playground, "sendInvitationMessage": True,
            "invitedUserMessageInfo": {"customizedMessageBody": message}}


def invite(email: str, playground: str) -> str:
    """Creates the guest through Microsoft Graph (Entra B2B) with the invitation e-mail; returns the guest's object ID."""
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as handle:
        json.dump(invitation_body(email, playground), handle)
    try:
        reply = json.loads(az("rest", "--method", "post", "--url", INVITATIONS, "--body", f"@{handle.name}", "-o", "json"))
    finally:
        os.unlink(handle.name)
    return reply["invitedUser"]["id"]


def grant(object_id: str, scope: str) -> str:
    """Foundry User on the project, unless the guest already has it."""
    existing = az("role", "assignment", "list", "--assignee", object_id, "--scope", scope, "--role", ROLE, "--query", "[0].id", "-o", "tsv")
    if existing and existing != "None":
        return f"rôle {ROLE} déjà attribué"
    az("role", "assignment", "create", "--assignee-object-id", object_id, "--assignee-principal-type", "User",
       "--role", ROLE, "--scope", scope, "-o", "none")
    return f"rôle {ROLE} attribué sur le projet"


def main() -> None:
    ap = argparse.ArgumentParser(description="Invite a user by email and grant Foundry User on the project.")
    ap.add_argument("email")
    args = ap.parse_args()
    email = args.email.strip()
    if not EMAIL.fullmatch(email):
        sys.exit(f"adresse e-mail invalide : {email!r}")

    environment = env("AZURE_ENV_NAME")
    playground = env("FOUNDRY_PLAYGROUND_URL")
    object_id = invite(email, playground)
    print(f"invitation envoyée à {email}, avec le lien du Playground")
    try:
        print(grant(object_id, project_scope(environment)))
    except SystemExit:
        print("l'attribution du rôle a échoué : l'invité existe sans rôle, à attribuer dans Access control (IAM) du projet")
        raise


if __name__ == "__main__":
    main()
