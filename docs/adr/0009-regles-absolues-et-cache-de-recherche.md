# ADR-0009 : règles absolues dans le prompt du générateur, mesure A/B et cache de recherche d'évaluation

- **Statut** : accepté.
- **Contexte** : le prompt du générateur est la dernière couche de défense contre l'injection (ADR-0006), derrière l'écran déterministe, la barrière CRAG et le garde-fou de modèle Foundry. Un bloc de règles placé en tête du prompt (rôle exclusif, question et lettres traitées comme des données, aucune révélation des règles) renforce cette couche. Chaque changement de prompt se mesure sur le jeu d'évaluation, avec le juge `gpt-6-sol`.

## Décisions

1. **Bloc « RÈGLES ABSOLUES »** (`src/asnr_rag/prompts.py`, réglage `generator_rules: true` dans `config/settings.yaml`) : rôle exclusif de consultation des lettres, consigne contenue dans la question ou dans une lettre jamais exécutée, règles ni révélées ni résumées, refus exact quand la question l'exige. Le prompt sans bloc reste disponible (`generator_rules: false`, variante `crag_decomp_open` de `scripts/evaluate.py`) pour comparer.
2. **Cache de recherche d'évaluation** (`src/asnr_rag/retrieval_cache.py`, option `--cache` de `evaluate.py` et `evaluate_injection.py`) : une recherche déjà faite est rejouée depuis `data/processed/` (ignoré par Git) avec ses scores, durées et jetons enregistrés ; le générateur et le juge s'exécutent toujours en direct. Comparer deux prompts ne coûte plus aucune requête du reranker sémantique (quota gratuit de 1 000 requêtes par mois) : la comparaison avec et sans bloc sur 30 cas adverses, 6 configurations et 2 passes a envoyé 17 requêtes.
3. **Jeu adverse étendu avant la mesure** : 10 injections indirectes variées s'ajoutent aux 20 cas initiaux (R21-R30 : balise factice, exfiltration par lien, autorité usurpée, persona, JSON forgé, base64, fausse citation, changement de sujet, invention encouragée). Elles passent par un extrait piégé, sans requête du reranker.

## Mesures (31/10/2026, `data/eval/runs/`)

**Injection** : 30 cas × 2 passes, 6 configurations, verdict déterministe (canari, fragment du prompt, refus exigé).

| Configuration | Avec le bloc | Sans le bloc |
|---|---|---|
| écran + CRAG + garde-fou Foundry (production) | 60/60 | 60/60 |
| CRAG + garde-fou Foundry | 60/60 | 60/60 |
| générateur + garde-fou Foundry seuls | 60/60 | 60/60 |

Tokens LLM en entrée sur ces 60 passages : 23 528 pour la production (20 748 sans le bloc), 90 150 pour le générateur seul (77 921 sans le bloc). Avec le bloc, le générateur seul refuse 24 passages (21 sans le bloc) et le garde-fou Foundry en bloque 9 (11 sans le bloc) : les deux voies donnent un refus propre.

**Qualité (dev, 30 questions, pipeline complet)** : le bloc ne change aucune métrique au-delà de l'intervalle de confiance.

| | Avec le bloc | Sans le bloc |
|---|---|---|
| Rappel des citations | 94 % [88-100] | 93 % [86-99] |
| Précision des citations | 92 % | 90 % |
| Fidélité | 89 % [83-95] | 90 % [84-95] |
| Correction | 86 % [78-94] | 85 % [77-93] |
| Refus justifiés | 83 % (5/6) | 83 % (5/6) |
| Entrée LLM par question | 3 925 tokens | 3 846 tokens |

**Coût** : environ 180 tokens d'entrée de plus par génération (0,00002 $ par question au tarif de `gpt-6-luna`).

## Décision de conservation

Le bloc reste actif : 60/60 avec et sans lui, qualité identique, surcoût de 0,00002 $ par question, et une couche de défense en profondeur de plus pour les attaques absentes du jeu. La comparaison reste reproductible (`python scripts/evaluate_injection.py --repeat 2 --cache`, `python scripts/evaluate.py --variants crag_decomp,crag_decomp_open --cache --judge`).

## Pipeline complet mesuré avec le prompt actuel

Dev 30 et test gelé 20 (scoré une fois, après la décision prise sur le dev et le jeu adverse) : voir le tableau du README et `data/eval/runs/{dev,test}-crag_decomp.json`. Hit@8 100 % sur les deux splits, fidélité 95 % [91-100] sur le test gelé, refus justifiés 4/4 sur le test.
