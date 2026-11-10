"""Public page: rendering (injection of the three values, Content-Security-Policy, safe data block) and storage account naming."""
from __future__ import annotations

import base64
import hashlib
import importlib.util
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SUBSCRIPTION = "00000000-0000-0000-0000-000000000000"  # placeholder: the real identifier stays out of the repository
FOUNDRY = "https://ai.azure.com/nextgen/r/abc,rg-x,,acct,proj/build/agents/asnr-rag-dev/build?tid=11111111-2222&x=\"y\""
API = "https://func-asnr-rag-dev.azurewebsites.net"


@pytest.fixture(scope="module")
def site():
    spec = importlib.util.spec_from_file_location("deploy_site", ROOT / "scripts" / "deploy_site.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def template(site):
    return site.TEMPLATE.read_text(encoding="utf-8")


def inline_script(page: str) -> str:
    return re.search(r"<script>(.*?)</script>", page, re.S).group(1)


def test_template_has_no_hardcoded_target_and_one_slot_per_value(site, template):
    assert template.count(site.PLACEHOLDER) == 1 and "ai.azure.com" not in template and "azurewebsites" not in template
    for slot in ("__CSP_HASH__", "__CONNECT_SRC__", "__API_URL_JSON__", "__EXAMPLES_JSON__"):
        assert template.count(slot) == 1, slot


def test_page_is_a_keyboard_driven_chat_without_unsafe_dom_calls(template):
    script = inline_script(template)
    assert 'event.key === "Enter" && !event.shiftKey' in script and "isComposing" in script  # Enter sends, Shift+Enter breaks the line
    assert 'role="log"' in template and 'aria-label="Votre question"' in template
    assert not any(bad in script for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", "eval(", "document.write"))


def test_citations_become_numbered_markers_and_source_chips_opening_a_dialog(template):
    script = inline_script(template)
    assert 'node("button", "ref"' in script and 'node("button", "src"' in script and "showModal" in script
    assert "/api/source?letter=" in script and "<dialog" in template and 'id="srcclose"' in template
    assert r"\[([^\[\],]+),([^\[\],]+)\]" in script  # same citation grammar as the backend


def visible_text(template: str) -> str:
    """What a visitor reads: the HTML outside the scripts, plus the string literals of the script (never identifiers or calls)."""
    markup = re.sub(r"<script\b[^>]*>.*?</script>", " ", template, flags=re.S)
    literals = re.findall(r'"((?:[^"\\\n]|\\.)*)"', inline_script(template))
    return markup + " " + " ".join(literals)


PLURAL_MARKER = r"\b[A-ZÀ-Ý]?[a-zà-ÿ]+\(s\)"


def test_the_interface_never_writes_optional_plurals_and_counts_dynamically(template):
    assert re.search(PLURAL_MARKER, "3 question(s) restante(s)")  # the detector does catch the forbidden form
    assert not re.search(PLURAL_MARKER, visible_text(template))
    assert 'plural(info.remaining_user, "question", "questions")' in inline_script(template)


def test_interface_uses_business_vocabulary_and_four_example_cards(template):
    assert "Lettres de suite d'inspection · EDF · 2023-2026" in template
    script = inline_script(template)
    assert "Plus d'exemples" not in template
    for label in ("Retrouver une exigence", "Comparer des fournisseurs", "Traçabilité", "Sécurité"):
        assert label in script
    assert ".card:hover .full" in template and ".card:focus-visible .full" in template  # full question on hover and keyboard focus
    assert "Accès complet sur invitation" in template and "Accès Foundry" not in template


def test_sources_read_as_site_date_item_and_keep_the_exact_reference_in_the_tooltip(template):
    script = inline_script(template)
    assert "function describe(" in script and "function exactRef(" in script and 'chip.title = "Source " + src.n + " : " + exactRef(src)' in script
    assert 'b.title = "Source " + src.n + " : " + exactRef(src)' in script


def test_cited_demande_is_highlighted_and_the_answer_can_be_copied(template):
    script = inline_script(template)
    assert 'node("mark", "hl")' in script and "function citedStart(" in script and "mark.hl {" in template
    assert "navigator.clipboard.writeText(plainAnswer(value))" in script and 'node("button", "copy", "Copier la réponse")' in script
    assert "Passage cité en surbrillance" in script


def test_passage_readability_fixes_glued_words_bullets_and_footnotes(template):
    script = inline_script(template)
    assert "function tidy(" in script and "GLUED" in script  # glued-word repair, display-only
    assert "function splitUnits(" in script and "UNIT_START" in script  # bullets and dashes become a real list
    assert "function footnoteSpan(" in script and "notes propres de la lettre" in script  # internal cross-references explained, not left dangling


def test_popup_title_is_the_readable_label_not_the_raw_letter_number(template):
    script = inline_script(template)
    assert 'dlgTitle.textContent = [shortSite(first.site), firstDate(first.date)]' in script
    assert 'dlgMeta.textContent = ["Lettre " + src.letter' in script


def test_quota_counter_is_deferred_until_the_first_live_question(template):
    script = inline_script(template)
    assert 'asked = true;' in script and 'else if (asked) { showQuota(info); } else { quota.textContent = ""; }' in script


def js_function(script: str, name: str) -> str:
    """Source of one top-level helper of the page's script (brace matching; the helpers have no braces inside strings)."""
    start = re.search(rf"\n\s*function {name}\(", script).start()
    depth = 0
    for j in range(script.index("{", start), len(script)):
        if script[j] == "{":
            depth += 1
        elif script[j] == "}":
            depth -= 1
            if depth == 0:
                return script[start:j + 1]
    raise AssertionError(name)


def run_helpers(template: str, expression: str):
    """Evaluate `expression` with the page's own highlight helpers, in Node (no browser)."""
    script = inline_script(template)
    stop = re.search(r"\n\s*var HL_STOP = .*?\};", script).group(0)
    units = re.search(r"\n\s*var UNIT_START = .*?/g;", script).group(0)
    names = ("citedStart", "hlFold", "hlStems", "sentenceAround", "trimmed", "splitUnits", "passageSegments", "evidenceSpans")
    code = "\n".join([stop, units, *(js_function(script, n) for n in names), f"console.log(JSON.stringify({expression}));"])
    done = subprocess.run(["node", "-e", code], capture_output=True, text=True, encoding="utf-8")
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node runs the page's own helpers")


@needs_node
def test_the_whole_inline_script_parses(template):
    """Syntax check of the page's whole script (read from stdin: it is too long for the command line)."""
    code = f"new Function({json.dumps(inline_script(template))});"
    done = subprocess.run(["node"], input=code, capture_output=True, text=True, encoding="utf-8")
    assert done.returncode == 0, done.stderr


@needs_node
def test_source_dialog_scrolls_to_the_first_highlight(template):
    script = inline_script(template)
    assert "revealHighlight(dlgBody);" in js_function(script, "fillSource")
    assert "dlgBody.scrollTop = 0;" in js_function(script, "openSource")
    code = "\n".join([
        "var mark = { getBoundingClientRect: function () { return { top: 500 }; } };",
        "var body = { scrollTop: 0, clientHeight: 400, getBoundingClientRect: function () { return { top: 100 }; },",
        "querySelector: function (selector) { return selector === 'mark.hl' ? mark : null; } };",
        "revealHighlight(body);",
        "var empty = { scrollTop: 12, querySelector: function () { return null; } };",
        "revealHighlight(empty);",
        "console.log(JSON.stringify({ top: body.scrollTop, empty: empty.scrollTop }));",
        js_function(script, "revealHighlight"),
    ])
    done = subprocess.run(["node", "-e", code], capture_output=True, text=True, encoding="utf-8")
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == {"top": 320, "empty": 12}


def spans_of(template: str, passage: str, claims: list[str]) -> list[str]:
    ranges = run_helpers(template, f"evidenceSpans({json.dumps(passage)}, {json.dumps(claims)})")
    return [passage[a:b] for a, b in ranges]


def claim_of(template: str, text: str, token: str) -> str:
    return run_helpers(template, f"sentenceAround({json.dumps(text)}, {text.index(token)}, {len(token)})")


@needs_node
def test_unnumbered_passage_highlights_the_sentence_the_answer_cites(template):
    passage = ("Contexte général sans rapport avec le sujet. Les inspecteurs ont demandé à vos représentants de présenter les actions engagées "
               "sur la surveillance des fournisseurs. Autre sujet traité ailleurs.")
    claim = "L'ASNR demande à EDF de présenter les actions engagées et le renforcement de la surveillance"
    [found] = spans_of(template, passage, [claim])
    assert found.startswith("Les inspecteurs") and found.endswith("fournisseurs.")


@needs_node
def test_no_highlight_without_three_shared_words(template):
    passage = "Les inspecteurs ont constaté une fuite d'huile sur le circuit auxiliaire."
    assert spans_of(template, passage, ["Les lettres précisent un délai ou aucun"]) == []
    assert spans_of(template, passage, []) == []


@needs_node
def test_nothing_is_highlighted_when_the_highlight_would_cover_the_whole_passage(template):
    passage = "Les inspecteurs ont demandé de présenter les actions engagées sur la surveillance des fournisseurs."
    assert spans_of(template, passage, ["EDF doit présenter les actions engagées sur la surveillance des fournisseurs"]) == []


@needs_node
def test_citation_after_the_full_stop_claims_the_sentence_that_has_just_closed(template):
    text = "Première phrase. Demande dont la portée est vaste [A, II.1] et une autre. Dernière phrase. [B, II.2]"
    assert claim_of(template, text, "[B, II.2]") == "Dernière phrase."  # the generator's real format: token after the full stop
    middle = claim_of(template, text, "[A, II.1]")
    assert middle == "Demande dont la portée est vaste et une autre." and "[" not in middle


@needs_node
def test_adjacent_citations_share_the_same_claim_and_a_numbered_item_is_not_a_sentence_end(template):
    text = "Un. Phrase deux est longue. [A, I.1] [B, I.2]"
    assert claim_of(template, text, "[B, I.2]") == claim_of(template, text, "[A, I.1]") == "Phrase deux est longue."
    inside = "Selon la demande II.2 EDF doit agir [A, II.2]."
    assert claim_of(template, inside, "[A, II.2]").startswith("Selon la demande II.2 EDF doit agir")


@needs_node
def test_dashes_and_bullet_signs_open_list_items(template):
    text = "Vous transmettrez : - Du renforcement de la surveillance ; - Du traitement des écarts ; - Autre point."
    units = run_helpers(template, f"splitUnits({json.dumps(text)}).map(function (u) {{ return [u.item, {json.dumps(text)}.slice(u.start, u.end)]; }})")
    assert units == [[False, "Vous transmettrez :"], [True, "Du renforcement de la surveillance ;"], [True, "Du traitement des écarts ;"],
                     [True, "Autre point."]]
    bullets = "Intro • Un • Deux"
    assert run_helpers(template, f"splitUnits({json.dumps(bullets)}).map(function (u) {{ return u.item; }})") == [False, True, True]


@needs_node
def test_segments_follow_sentences_and_semicolons_but_not_abbreviations(template):
    assert run_helpers(template, "passageSegments('Premier ; second. Troisième').map(function (r) { return 'Premier ; second. Troisième'.slice(r[0], r[1]); })") == [
        "Premier ;", "second.", "Troisième"]
    assert len(run_helpers(template, "passageSegments('Voir p. 8 du document.')")) == 1


@needs_node
def test_stems_ignore_case_accents_and_short_words(template):
    stems = run_helpers(template, "hlStems('Présenter les ACTIONS engagées')")
    assert "presen" in stems and "action" in stems and "engage" in stems and "les" not in stems


@needs_node
def test_cited_demande_starts_at_its_own_label_not_at_a_sibling(template):
    text = "Contexte. Demande II.20 : autre sujet. Plus loin, Demande II.2 : la cible exacte."
    at = run_helpers(template, f"citedStart({json.dumps(text)}, 'II.2')")
    assert text[at:].startswith("Demande II.2 : la cible exacte")
    assert run_helpers(template, f"citedStart({json.dumps('Demande II.20 : seulement.')}, 'II.2')") == -1


def test_saturated_blue_is_reserved_for_the_user_bubble(template):
    """The user's bubble is the only saturated blue: links, hover states and the send button use the dark navy or a neutral."""
    assert template.count("var(--user)") == 1 and ".user .bubble { background: var(--user)" in template
    assert "--accent:#0b4f8a;" in template and "--cardline:#b8d3eb;" in template
    assert "background: var(--fg); color: var(--bg)" in template  # send button: neutral, not blue


def test_suggested_cards_are_white_with_a_light_blue_border_and_dark_blue_text(template):
    rule = re.search(r"\.card \{(.*?)\}", template, re.S).group(1)
    assert "background: var(--card)" in rule and "border: 1px solid var(--cardline)" in rule and "color: var(--chipfg)" in rule


def test_the_bloc_number_serves_the_lookup_only_and_never_reaches_the_screen(template):
    script = inline_script(template)
    assert '" · bloc "' not in script and "p.block" not in script
    assert "function plainItem(" in script and script.count("plainItem(") >= 5  # label, tooltip, pop-up, copied text
    assert "(src.claims = src.claims || []).push(sentenceAround(text, at, token.length))" in script
    assert "passageText(p, src.claims)" in script and "function distinguish(" in script  # equal labels are told apart


def test_live_answers_carry_switchable_thumbs_without_a_success_message(template):
    script = inline_script(template)
    assert "API && !recordedSources" in script  # recorded examples are not rated
    assert '"/api/feedback"' in script and "feedback_id: id" in script
    assert "state.rating === rating" in script and 'classList.remove("on")' in script and 'setAttribute("aria-pressed"' in script
    assert "function feedbackId()" in script and "Merci pour votre avis" not in script
    assert "Réponse utile" in script and "Réponse à améliorer" in script
    assert "Je n'ai pas trouvé d'élément" in script and "Je réponds uniquement aux questions" in script
    assert ".thumb.on" in template and ".flip svg" in template
    assert "createElementNS" in script and "innerHTML" not in script


@needs_node
def test_feedback_buttons_switch_the_selected_thumb_without_a_success_message(template):
    script = inline_script(template)
    vote = js_function(script, "vote")
    code = "\n".join([
        "var SOURCE_TIMEOUT_MS = 20000, calls = [];",
        "function call(path, options) { calls.push(JSON.parse(options.body)); return Promise.resolve({ body: { status: 'ok' } }); }",
        "function button() { var classes = {}, attrs = {}; return { disabled: false,",
        "classList: { add: function (x) { classes[x] = true; }, remove: function (x) { delete classes[x]; }, contains: function (x) { return !!classes[x]; } },",
        "setAttribute: function (k, v) { attrs[k] = v; }, view: function () { return { on: !!classes.on, pressed: attrs['aria-pressed'], disabled: this.disabled }; } }; }",
        "var up = button(), down = button(), buttons = [up, down], note = { textContent: '' }, state = { rating: null, pending: false };",
        "function send(rating, chosen) { return new Promise(function (resolve) { vote(rating, 'answer', 'a'.repeat(32), chosen, buttons, note, state); setImmediate(resolve); }); }",
        "(async function () { await send('up', up); await send('down', down); await send('down', down);",
        "console.log(JSON.stringify({ calls: calls, up: up.view(), down: down.view(), state: state, note: note.textContent })); })();",
        vote,
    ])
    done = subprocess.run(["node", "-e", code], capture_output=True, text=True, encoding="utf-8")
    assert done.returncode == 0, done.stderr
    result = json.loads(done.stdout)
    assert result["calls"] == [
        {"rating": "up", "kind": "answer", "feedback_id": "a" * 32},
        {"rating": "down", "kind": "answer", "feedback_id": "a" * 32},
    ]
    assert result["up"] == {"on": False, "pressed": "false", "disabled": False}
    assert result["down"] == {"on": True, "pressed": "true", "disabled": False}
    assert result["state"]["rating"] == "down" and result["note"] == ""


def test_legal_mentions_live_in_an_about_dialog(template):
    assert 'id="aboutbtn"' in template and "<summary>" not in template


def test_cards_show_the_question_only_the_category_stays_in_the_tooltip(template):
    script = inline_script(template)
    assert 'b.title = tag;' in script and "aria-label\", tag + \" : \" + item.question" in script
    assert 'node("span", "tag"' not in script  # no second, duplicate text line on the card


def test_about_and_quality_are_two_equal_footer_buttons_opening_their_own_dialogs(template):
    script = inline_script(template)
    foot = re.search(r'<nav class="foot".*?</nav>', template, re.S).group(0)
    assert 'id="qualitybtn"' in foot and 'id="aboutbtn"' in foot and "<details" not in template  # two siblings, no nesting
    assert ">Évaluation du RAG</button>" in foot and ">Évaluation du RAG</h2>" in template
    assert '<dialog id="aboutdlg"' in template and "mentions-legales" in template and "non affiliée à l'ASNR ni à EDF" in template
    assert 'showDialog(aboutDlg)' in script and "function hideDialog(" in script


def test_quality_panel_shows_key_figures_and_discloses_the_details(site, template):
    script = inline_script(template)
    assert "function qualityHighlights(" in script and "ev.highlights.forEach" in script
    assert 'node("details", "eval-details")' in script and 'node("summary", "", "Voir le détail des mesures")' in script
    assert 'node("p", "sub", "Évaluation du RAG et évaluation Foundry : même juge "' in script
    assert "Pipeline CRAG (Corrective RAG)" in script
    assert "pas deux preuves indépendantes" in script
    evaluation = site.load_json(site.EVALUATION)
    rr = next(metric for metric in evaluation["details"] if metric["key"] == "rr")
    assert "note" not in rr and "Fourchette" not in script and "function interval(" not in script
    assert "0,001 $" in script and "ev.details.forEach" in script and "m.term" in script


def test_both_dialog_bodies_scroll_and_show_it(template):
    assert 'id="srcbody" class="dlgbody"' in template and 'id="evalbody" class="dlgbody"' in template
    rule = re.search(r"\.dlgbody \{(.*?)\}", template, re.S).group(1)
    assert "overflow-y: auto" in rule and "min-height: 0" in rule and "background-attachment: local, local, scroll, scroll" in rule


def test_hidden_card_overlay_is_only_shown_on_hover_or_focus(template):
    """Regression: a second `display` declaration in the same rule made every card overlay visible at once, stacked over the next row."""
    rule = re.search(r"\.card \.full \{(.*?)\}", template, re.S).group(1)
    assert re.findall(r"(?<![-\w])display\s*:\s*([\w-]+)", rule) == ["none"]
    shown = re.search(r"\.card:hover \.full, \.card:focus-visible \.full \{(.*?)\}", template, re.S).group(1)
    assert "display: flex" in shown


def test_header_facts_come_from_the_manifest_and_fall_back_to_the_static_wording(site, template, tmp_path):
    manifest = tmp_path / "corpus.csv"
    manifest.write_text("doc_id,letter_ref,inspection_date\n1,A-1,12/01/2023\n2,A-2,01/07/2026 au 02/07/2026\n3,A-2,16/09/2025\n", encoding="utf-8")
    assert site.corpus_stats(manifest) == {"letters": 2, "from_year": 2023, "to_year": 2026, "last_inspection": "02/07/2026"}
    manifest.write_text("doc_id,letter_ref,inspection_date\n", encoding="utf-8")
    assert site.corpus_stats(manifest) == {}
    real = site.corpus_stats()
    assert real["letters"] >= 100 and real["from_year"] <= real["to_year"]
    assert "plural(c.letters, \"lettre\", \"lettres\")" in inline_script(template)


def test_acronym_tooltip_shows_only_the_meaning(template):
    script = inline_script(template)
    assert 'node("abbr", "gl"' in script and "function withGlossary(" in script and "abbr.gl:hover::after" in template
    assert "abbr.gl:focus::after" in template  # the definition shows on keyboard focus too
    assert "^[A-Z]{2,8}$" in script and 'el.setAttribute("data-def", entry.definition)' in script
    assert 'el.setAttribute("aria-label", entry.definition)' in script
    assert 'entry.acronym + " : " + entry.definition' not in script and "entry.source.letter" not in script


@needs_node
def test_acronym_tooltip_and_accessible_name_equal_the_definition(template):
    script = inline_script(template)
    code = "\n".join([
        "var document = { createElement: function (tag) { return { tagName: tag, setAttribute: function (name, value) { this[name] = value; } }; } };",
        js_function(script, "node"),
        js_function(script, "acronym"),
        "var el = acronym({ acronym: 'ASNR', definition: 'Autorité de sûreté nucléaire et de radioprotection',",
        "source: { letter: 'CODEP-DCN-2025-040902', page: 1 } });",
        "console.log(JSON.stringify({ text: el.textContent, tooltip: el['data-def'], label: el['aria-label'] }));",
    ])
    done = subprocess.run(["node", "-e", code], capture_output=True, text=True, encoding="utf-8")
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == {
        "text": "ASNR",
        "tooltip": "Autorité de sûreté nucléaire et de radioprotection",
        "label": "Autorité de sûreté nucléaire et de radioprotection",
    }


def test_quality_panel_is_a_dialog_filled_from_the_evaluation_data(template):
    script = inline_script(template)
    assert '<dialog id="evaldlg"' in template and 'id="qualitybtn"' in template and "function openQuality(" in script
    assert "ev.details.forEach" in script and "node(\"table\", \"evaltable\")" in script
    assert 'node("colgroup")' in script and 'node("col", "eval-metric-col")' in script
    assert ".eval-metric-col { width: 56%; }" in template and ".eval-result-col { width: 44%; }" in template
    assert ".eval-part strong { white-space: nowrap; }" in template and ".eval-part { grid-template-columns: minmax(0, 1fr); gap: .05rem; }" in template
    assert "ev.splits" not in script and "Test gelé" not in script and "Réglage" not in script
    assert 'node("th", "", "Indicateur")' in script and 'node("th", "", "Résultat")' in script
    assert 'm.source + " · " + m.sample_label' in script and "Foundry" in script
    assert "ev.questions" in script and "ev.period.from" in script and "evaluation.highlights.length" in script


def test_page_data_gathers_examples_header_glossary_and_quality(site):
    data = site.page_data()
    assert set(data) >= {"examples", "corpus", "glossary", "evaluation"}
    assert len(data["glossary"]["entries"]) >= 100 and data["evaluation"]["questions"] > 0
    assert {m["key"] for m in data["evaluation"]["highlights"]} == {
        "hit", "faithfulness", "groundedness", "injection_defended", "cost_usd_per_q", "p50_s",
    }
    assert {m["key"] for m in data["evaluation"]["details"]} >= {"hit", "faithfulness", "foundry", "citations"}


def test_every_published_acronym_survives_the_page_pattern(site, template):
    entries = site.load_json(site.GLOSSARY)["entries"]
    assert all(re.fullmatch(r"[A-Z]{2,8}", e["acronym"]) and e["definition"] and e["source"]["letter"] for e in entries)
    page = site.render(template, FOUNDRY, API, {"examples": [], "glossary": {"entries": entries}})
    assert page.count('"acronym"') == len(entries) and "</script><script" not in page


def test_render_injects_the_escaped_invitation_link_and_the_api(site, template):
    page = site.render(template, FOUNDRY, API, {"examples": []})
    assert "&amp;x=&quot;y&quot;" in page and page.count("tid=11111111-2222") == 1
    assert 'var API = "https://func-asnr-rag-dev.azurewebsites.net";' in page
    assert f"connect-src {API};" in page
    assert not any(slot in page for slot in ("__CSP_HASH__", "__CONNECT_SRC__", "__API_URL_JSON__", "__EXAMPLES_JSON__", site.PLACEHOLDER))


def test_csp_allows_exactly_the_inline_script(site, template):
    page = site.render(template, FOUNDRY, API, {"examples": []})
    digest = base64.b64encode(hashlib.sha256(inline_script(page).encode()).digest()).decode()
    assert f"script-src 'sha256-{digest}'" in page and "default-src 'none'" in page and "unsafe-eval" not in page
    assert "unsafe-inline" not in re.search(r"script-src [^;]*;", page).group(0)


def test_examples_cannot_break_out_of_their_data_block(site, template):
    evil = {"examples": [{"question": "q", "answer": "</script><script>alert(1)</script> <!-- __CSP_HASH__"}]}
    page = site.render(template, FOUNDRY, API, evil)
    block = re.search(r'<script id="examples-data" type="application/json">(.*?)</script>', page, re.S).group(1)
    assert "<" not in block and json.loads(block) == evil
    assert page.count("<script") == 2  # the data block and the inline script only


def test_without_api_the_page_shows_examples_only(site, template):
    page = site.render(template, FOUNDRY)
    assert "connect-src 'none'" in page and 'var API = "";' in page


@pytest.mark.parametrize("url", ["http://ai.azure.com/x", "https://evil.example/ai.azure.com", "https://ai.azure.com.evil.example/",
                                 "javascript:alert(1)", ""])
def test_render_rejects_other_invitation_targets(site, url):
    with pytest.raises(ValueError):
        site.render("x", url)


@pytest.mark.parametrize("api", ["http://f.azurewebsites.net", "https://evil.example", "https://f.azurewebsites.net.evil.example",
                                 "https://f.azurewebsites.net/api?x=1", "https://f.azurewebsites.net/path"])
def test_render_rejects_other_api_targets(site, template, api):
    with pytest.raises(ValueError):
        site.render(template, FOUNDRY, api)


def test_api_origin_drops_a_trailing_slash(site):
    assert site.api_origin(API + "/") == API and site.api_origin("") == ""


def test_readable_name_comes_first_and_the_hashed_name_is_the_fallback(site):
    names = site.candidate_names(SUBSCRIPTION, "rg-asnr-rag-dev")
    assert names[0] == "asnrragazurefoundry" and names[1] == site.account_name(SUBSCRIPTION, "rg-asnr-rag-dev")
    assert all(3 <= len(n) <= 24 and n.isalnum() and n == n.lower() for n in names)
    assert names[1] != site.account_name(SUBSCRIPTION, "rg-asnr-rag-prod")


def test_rendered_page_uses_unix_newlines_so_the_hash_matches_the_served_bytes(site, template):
    page = site.render(template, FOUNDRY, API, {"examples": [{"kind": "lookup", "question": "q", "answer": "a\nb"}]})
    assert "\r" not in page


def test_recorded_examples_file_is_valid_when_present(site):
    data = site.load_demo_data()
    examples = data.get("examples", [])
    assert not examples or sorted(i["kind"] for i in examples) == ["comparison", "lookup", "robustness", "traceability"]
    for item in examples:
        assert item["question"] and item["answer"] and not re.search(r"\w\(s\)", item["answer"] + item["question"])
        for source in item.get("sources", []):
            assert source["letter"] and source["item"] and source["passages"]
            assert all(p["text"] and len(p["text"]) <= 6000 for p in source["passages"])
            assert all(not p.get("url") or p["url"].startswith("https://") for p in source["passages"])
