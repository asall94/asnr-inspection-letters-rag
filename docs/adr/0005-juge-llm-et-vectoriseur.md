# ADR-0005 : juge LLM (fidélité et correction) et vectoriseur de l'index

- **Statut** : accepté.
- **Contexte** : compléter les métriques du code (ADR-0004) par la fidélité et la correction des réponses, et donner la recherche hybride aux agents du portail Foundry.

## Juge LLM

1. **Modèle** `gpt-6-sol` (Global Standard, 2 $ / 10 $ par million de tokens), distinct du générateur `gpt-6-luna` ; le code refuse un juge identique au générateur (`check_independent`, testé).
2. **Fidélité** : affirmations élémentaires de la réponse soutenues par les extraits / affirmations. **Correction** : faits de la réponse de référence présents dans la réponse / faits ; un refus vaut 0 ; les contradictions sont comptées.
3. **Cadre** : les extraits sont présentés comme des lettres de l'ASNR (ancienne ASN) adressées à EDF ; sans ce cadre, le juge rejetait « l'ASNR demande à EDF » (fidélité 81 % en CRAG au dev, 95 % avec le cadre).
4. **Verdicts auditables** par question dans `data/eval/runs/` ; `scripts/evaluate.py --rejudge` rejoue le juge sans régénérer. Coût : 0,15 à 0,31 $ par variante et par split.
5. **Contrôles** (`scripts/check_judge.py`) : réponse de référence contre elle-même, correction 100 % ; réponse d'une autre lettre, correction sous 50 % dans 100 % des cas ; phrase inventée (astreinte de 15 000 €) signalée non soutenue dans 100 % des cas.

## Évaluations natives Foundry

`scripts/foundry_eval.py` envoie un run enregistré à l'évaluation cloud du projet : **Groundedness**, **Relevance** et **Response Completeness**, juge `gpt-6-sol`, résultats dans l'onglet Évaluation (rôle `Foundry User`). Les réponses refusées restent mesurées par les métriques du code.

Échelle 1 à 5, seuil 3, mesure du 31/10/2026 : dev (25 réponses) 4,68 / 4,52 / 4,56 ; test (16 réponses) 4,75 / 4,50 / 4,25. Réussites : 23/25, 25/25, 24/25 au dev ; 15/16, 16/16, 15/16 au test. Même ordre de grandeur que la fidélité du juge (89 % dev, 95 % test). Fichiers : `data/eval/runs/foundry-{dev,test}-crag_decomp.json`.

## Vectoriseur de l'index

`asnr-letters-request` porte un vectoriseur Azure OpenAI (`text-embedding-3-small`, identité managée du service Search, rôle `Cognitive Services OpenAI User`) : un agent du portail lance la recherche hybride (`vector_semantic_hybrid`). Application sans réindexation (`python scripts/ingest.py --schema-only`) ; vérifié : la bonne demande en rang 1. Le pipeline et l'agent hébergé vectorisent côté code, avec le même modèle.
