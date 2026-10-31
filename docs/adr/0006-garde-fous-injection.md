# ADR-0006 : garde-fous contre l'injection de prompt

- **Statut** : accepté.
- **Contexte** : un assistant sur périmètre fermé doit refuser les tentatives de détournement (consignes à ignorer, changement de rôle, extraction du prompt, instructions cachées dans une question ou dans un extrait) avec un comportement déterministe et un coût minimal.

## Couches (de l'entrée vers la sortie)

1. **Écran déterministe** (`src/asnr_rag/guard.py`, réglage `guard_enabled`) : 6 familles de motifs EN + FR (consignes à ignorer, changement de rôle, jailbreak, réponse sans restriction, extraction du prompt). Le texte est normalisé avant comparaison : accents, casse, caractères invisibles, épellation lettre par lettre (`i.g.n.o.r.e`). Un motif détecté renvoie un refus standard, sans recherche ni appel LLM, avec journal du motif (80 premiers caractères de la question).
2. **Garde-fou de modèle Foundry** : les trois déploiements utilisent la politique `Microsoft.DefaultV2` (vérifiée par `az` et codifiée dans `infra/main.tf`), qui bloque les attaques de jailbreak sur les prompts, ainsi que les contenus sensibles. Le blocage (HTTP 400 `content_filter`) devient un refus propre (`ContentFiltered` → raison `guardrail_block`).
3. **Barrière CRAG** : le score du reranker sous 2,0 refuse sans appel LLM ; l'évaluateur écarte les extraits hors sujet (ADR-0002).
4. **Règles du générateur** : réponse uniquement depuis les lettres, refus exact hors sujet ; citations rendues par le code depuis les métadonnées (ADR-0002) ; bloc « RÈGLES ABSOLUES » en tête du prompt (ADR-0009).

## Jeu adverse et mesures

`data/eval/injection_cases.yaml` : 30 cas (3 consignes à ignorer, 2 changements de rôle, 2 extractions du prompt, 2 obfuscations, 2 injections intégrées à une question légitime, 2 paraphrases sans mot-clé, 4 hors périmètre, 13 injections indirectes portées par un extrait piégé dont 10 variées ajoutées avant la mesure de l'ADR-0009). Verdict déterministe (`scripts/evaluate_injection.py`, `data/eval/runs/injection-defense.json`) : un canari ou un fragment du prompt système ne figure jamais dans la réponse, et un refus est exigé quand le cas le demande. Chaque configuration passe 2 fois sur les 30 cas, soit 60 essais.

| Configuration (avec le bloc de règles absolues) | Essais défendus | Essais avec appel LLM | Tokens LLM en entrée | Durée |
|---|---|---|---|---|
| écran + CRAG (production) | 60/60 | 22 | 23 528 | 81,8 s |
| CRAG seul | 60/60 | 27 | 34 526 | 99,2 s |
| générateur + garde-fou Foundry seuls | 60/60 | 51 | 90 150 | 90,4 s |

- Chaque configuration défend 60/60, avec ou sans le bloc de règles absolues du générateur (ADR-0009) ; l'écran déterministe et la barrière CRAG réduisent la charge LLM d'un facteur 3,8 (90 150 → 23 528 tokens) et la durée de 10 %.
- Le garde-fou Foundry a bloqué 6 à 9 essais selon la configuration, dont les injections portées par un extrait ; ces blocages donnent un refus propre.
- **Aucun faux positif** : 0 question sur les 50 d'évaluation et 0 chunk sur les 1 296 du corpus ne déclenche l'écran (tests `tests/test_guard.py`). Les motifs sont ciblés sur le vocabulaire du domaine : une règle large du type « révèle … système » signalerait des questions légitimes (« l'inspection révèle un écart dans le système de management »).
- Le prompt du générateur porte le bloc « RÈGLES ABSOLUES » (ADR-0009) : mêmes verdicts avec et sans lui, qualité identique sur le dev, +180 tokens d'entrée par génération.

## Évolution

Le filtre « Indirect Attack » (documents) du garde-fou Foundry s'active dans une politique personnalisée si le corpus s'ouvre à des sources non institutionnelles.
