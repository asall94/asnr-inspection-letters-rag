# ADR-0006 : garde-fous contre l'injection de prompt

- **Statut** : accepté.
- **Contexte** : un assistant à périmètre fermé refuse les détournements (consignes à ignorer, changement de rôle, extraction du prompt, instructions cachées dans une question ou un extrait) de façon explicite, uniforme et au coût minimal.

## Couches (de l'entrée vers la sortie)

1. **Filtre par motifs** (`src/asnr_rag/guard.py`, réglage `guard_enabled`) : 6 familles EN + FR sur texte normalisé (accents, casse, caractères invisibles, épellation `i.g.n.o.r.e`) ; refus standard sans recherche ni appel LLM, motif journalisé.
2. **Garde-fou de modèle Foundry** : politique `Microsoft.DefaultV2` sur les trois déploiements (codifiée dans `infra/main.tf`) ; un blocage (HTTP 400 `content_filter`) devient un refus propre (`guardrail_block`).
3. **Barrière CRAG** : reranker sous 2,0 = refus sans appel LLM ; l'évaluateur écarte les extraits hors sujet (ADR-0002).
4. **Règles du générateur** : réponse uniquement depuis les lettres, refus exact hors sujet, citations rendues par le code, bloc « RÈGLES ABSOLUES » en tête du prompt (ADR-0009).

## Mesures

Jeu adverse `data/eval/injection_cases.yaml` : 30 cas (consignes à ignorer, changements de rôle, extractions du prompt, obfuscations, injections dans une question légitime, paraphrases, hors périmètre, 13 injections indirectes portées par un extrait piégé).

| Configuration (avec règles absolues) | Essais défendus | Essais avec appel LLM | Tokens LLM en entrée | Durée |
|---|---|---|---|---|
| écran + CRAG (production) | 60/60 | 22 | 23 528 | 81,8 s |
| CRAG seul | 60/60 | 27 | 34 526 | 99,2 s |
| générateur + garde-fou Foundry seuls | 60/60 | 51 | 90 150 | 90,4 s |

- Le filtre et la barrière CRAG divisent la charge LLM par 3,8 (90 150 → 23 528 tokens) et la durée de 10 %.
- Le garde-fou Foundry bloque 6 à 9 essais selon la configuration, dont les injections portées par un extrait.
- **0 faux positif** sur les 50 questions d'évaluation et les 1 296 chunks (`tests/test_guard.py`) : les motifs ciblent le vocabulaire du domaine.
