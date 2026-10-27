# ADR-0005 : juge LLM (fidélité et correction) et vectoriseur de l'index

- **Statut** : accepté.
- **Contexte** : compléter les métriques déterministes (ADR-0004) par deux mesures de qualité de réponse, et donner la recherche hybride aux agents du portail Foundry.

## Juge LLM

1. **Modèle** : `gpt-6-sol` (déploiement Foundry, Global Standard, 2 $ / 10 $ par million de tokens), distinct du générateur et de l'évaluateur `gpt-6-luna`. Le code refuse un juge identique au générateur (`check_independent`, testé).
2. **Fidélité aux sources** : le juge découpe la réponse en affirmations élémentaires et marque chacune « soutenue » ou non par les extraits envoyés au générateur. Score = affirmations soutenues / affirmations.
3. **Correction** : le juge extrait les faits de la réponse de référence et marque chacun « présent », « absent » ou « contredit » dans la réponse. Score = faits présents / faits ; une réponse refusée vaut 0 ; les contradictions sont comptées.
4. **Verdicts auditables** : les listes d'affirmations non soutenues et de faits manquants sont conservées par question dans `data/eval/runs/`. Les extraits sont conservés dans les runs : `scripts/evaluate.py --rejudge` rejoue le juge sans régénérer.
5. **Cadre du juge** : les extraits sont des lettres de l'ASNR (ancienne ASN) adressées à EDF. Sans ce cadre, le juge rejetait l'attribution « l'ASNR demande à EDF » (fidélité 81 % en CRAG sur le dev) ; avec le cadre, il juge le contenu (95 %).
6. **Contrôles du juge** (`scripts/check_judge.py`, `data/eval/runs/judge-check.json`) :

| Contrôle | Attendu | Mesuré |
|---|---|---|
| réponse de référence contre elle-même | correction 100 % | 100 % |
| réponse de référence d'une autre lettre | correction < 50 % | 100 % des cas |
| vraie réponse + phrase inventée (astreinte de 15 000 €) | phrase signalée non soutenue | 100 % des cas |

7. **Usage** : les métriques déterministes restent premières ; le juge complète. Coût : 0,15 à 0,31 $ par variante et par split.

## Vectoriseur de l'index

- `asnr-letters-request` porte un vectoriseur Azure OpenAI (`text-embedding-3-small`, identité managée du service Search, rôle `Cognitive Services OpenAI User`). Le service vectorise lui-même une question en texte : un agent du portail Foundry peut lancer la recherche hybride (`vector_semantic_hybrid`).
- Le schéma s'applique sur l'index existant, sans réindexation : `python scripts/ingest.py --schema-only`.
- Vérifié : une requête texte + `VectorizableTextQuery` renvoie la bonne demande en rang 1.
- Le pipeline et l'agent hébergé gardent la vectorisation côté code (identique, un seul modèle d'embedding).
