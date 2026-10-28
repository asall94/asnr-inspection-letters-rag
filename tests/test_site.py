"""Recruiter page: template rendering and storage account naming (no Azure call)."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def site():
    spec = importlib.util.spec_from_file_location("deploy_site", ROOT / "scripts" / "deploy_site.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_template_carries_the_url_twice_and_no_hardcoded_target(site):
    text = site.TEMPLATE.read_text(encoding="utf-8")
    assert text.count(site.PLACEHOLDER) == 2 and "ai.azure.com" not in text


def test_render_injects_an_escaped_portal_url(site):
    url = "https://ai.azure.com/nextgen/r/abc,rg-x,,acct,proj/build/agents?tid=11111111-2222&x=\"y\""
    page = site.render(site.TEMPLATE.read_text(encoding="utf-8"), url)
    assert site.PLACEHOLDER not in page and page.count("&amp;x=&quot;y&quot;") == 2
    assert "redirigé vers Foundry" in page and 'http-equiv="refresh"' in page


@pytest.mark.parametrize("url", ["http://ai.azure.com/x", "https://evil.example/ai.azure.com", "https://ai.azure.com.evil.example/", "javascript:alert(1)", ""])
def test_render_rejects_other_targets(site, url):
    with pytest.raises(ValueError):
        site.render("x", url)


def test_account_name_is_valid_and_stable(site):
    name = site.account_name("9b002981-82da-4e3f-b671-dac15978db4c", "rg-asnr-rag-dev")
    assert name == site.account_name("9b002981-82da-4e3f-b671-dac15978db4c", "rg-asnr-rag-dev")
    assert 3 <= len(name) <= 24 and name.isalnum() and name == name.lower()
    assert name != site.account_name("9b002981-82da-4e3f-b671-dac15978db4c", "rg-asnr-rag-prod")


def test_readable_name_comes_first_and_the_hashed_name_is_the_fallback(site):
    names = site.candidate_names("9b002981-82da-4e3f-b671-dac15978db4c", "rg-asnr-rag-dev")
    assert names[0] == "asnrrag" and names[1] == site.account_name("9b002981-82da-4e3f-b671-dac15978db4c", "rg-asnr-rag-dev")
    assert all(3 <= len(n) <= 24 and n.isalnum() and n == n.lower() for n in names)
