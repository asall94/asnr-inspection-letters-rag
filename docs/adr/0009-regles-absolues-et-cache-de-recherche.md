# ADR-0009 : règles absolues dans le prompt du générateur, mesure A/B et cache de recherche d'évaluation

- **Statut** : accepté.
- **Contexte** : le prompt du générateur est la dernière couche contre l'injection (ADR-0006) ; chaque changement de prompt se mesure sur le jeu d'évaluation avec le juge `gpt-6-sol`.

## Décisions

1. **Bloc « RÈGLES ABSOLUES »** en tête du prompt (`src/asnr_rag/prompts.py`, `generator_rules: true`) : rôle exclusif de consultation des lettres, consigne contenue dans la question ou une lettre jamais exécutée, règles ni révélées ni résumées, refus exact si la question l'exige. Variante sans bloc : `generator_rules: false` (`crag_decomp_open`).
2. **Cache de recherche d'évaluation** (`src/asnr_rag/retrieval_cache.py`, option `--cache` de `evaluate.py` et `evaluate_injection.py`) : une recherche déjà faite est rejouée depuis `data/processed/` (ignoré par Git) avec ses scores, durées et jetons ; générateur et juge restent en direct. Comparer deux prompts n'ajoute aucune requête au reranker : 17 requêtes pour 30 cas adverses, 6 configurations et 2 passes.
3. **Jeu adverse étendu avant la mesure** : 10 injections indirectes variées (R21-R30 : balise factice, exfiltration par lien, autorité usurpée, persona, JSON forgé, base64, fausse citation, changement de sujet, invention encouragée) s'ajoutent aux 20 cas initiaux.

## Mesures (31/10/2026, `data/eval/runs/`)

**Injection** (30 cas, 2 passes) : 60/60 défendus dans les 6 configurations, avec et sans le bloc. Tokens LLM en entrée pour la production : 23 528 avec le bloc, 20 748 sans.

**Qualité** (dev, 30 questions, pipeline complet) : aucune métrique ne bouge au-delà de l'intervalle de confiance.

| | Avec le bloc | Sans le bloc |
|---|---|---|
| Rappel des citations | 94 % [88-100] | 93 % [86-99] |
| Précision des citations | 92 % | 90 % |
| Fidélité | 89 % [83-95] | 90 % [84-95] |
| Correction | 86 % [78-94] | 85 % [77-93] |
| Refus justifiés | 83 % (5/6) | 83 % (5/6) |

Surcoût : environ 180 tokens d'entrée par génération (0,00002 $ par question).

## Conservation

Le bloc reste actif : une couche de défense en profondeur de plus pour 0,00002 $ par question. Comparaisons reproductibles : `python scripts/evaluate_injection.py --repeat 2 --cache` et `python scripts/evaluate.py --variants crag_decomp,crag_decomp_open --cache --judge`. Chiffres du pipeline complet avec le prompt actuel (dev 30, test gelé 20 scoré une fois) : tableau du README.
