# ADR-0004 : résultats d'évaluation, réglage du CRAG et agent hébergé Foundry

- **Statut** : accepté.
- **Contexte** : mesurer les variantes de recherche et de génération (ADR-0002) sur le jeu de 50 questions (ADR-0003), avec le juge LLM (ADR-0005), puis publier le pipeline comme agent hébergé dans Foundry.

## Méthode

Variantes : `keyword`, `vector`, `hybrid`, `hybrid_rerank` (recherche seule), `rag` (génération sans CRAG), `crag` (pipeline complet), mesurées par `scripts/evaluate.py` ; résultats dans `data/eval/runs/` (commit, réglages, détail par question). Métriques du code : Hit@8, MRR, rappel, rappel et précision des citations (comparaison exacte des couples lettre/demande), refus justifiés, faux refus, latence p50/p95, tokens, coût (tarifs Azure Retail Prices, France Central, Standard global) ; juge : ADR-0005 ; intervalles : bootstrap 95 %. Réglages sur le split **dev** (30 questions) ; le split **test** (20 questions) est mesuré sur le code figé de chaque version (V1, commit `eb34f14`, puis V2 avec décomposition des comparaisons, ADR-0007), sans réglage.

## Recherche seule, dev

| Variante | Hit@8 | MRR | Rappel | p50 |
|---|---|---|---|---|
| keyword | 100 % | 0,91 | 93 % | 0,04 s |
| vector | 92 % | 0,78 | 84 % | 0,28 s |
| hybrid | 96 % | 0,86 | 90 % | 0,37 s |
| **hybrid_rerank** | **100 %** | **0,92** | **96 %** | 0,50 s |

## Découpage par demande contre découpage fixe, dev

Même pipeline `crag`, index `asnr-letters-fixed` (2 404 chunks de 1 000 caractères) contre `asnr-letters-request` (1 296 chunks).

| Découpage | Hit@8 | MRR | Rappel | Rappel citations | Faux refus |
|---|---|---|---|---|---|
| fixed | 96 % [88-100] | 0,79 | 93 % | 0 % (chunks sans numéro de demande) | 4 % |
| **request** | **100 %** | **0,92** | **96 %** | **94 %** | **0 %** |

Le découpage par demande apporte `item_id`, donc la citation exacte, avec un MRR de +0,13 et 46 % de chunks en moins.

## Pipeline complet, V1 (CRAG sans décomposition)

| Variante | Split | Rappel citations | Refus justifiés | Faux refus | Fidélité | Correction | p50 / p95 | $/question |
|---|---|---|---|---|---|---|---|---|
| rag | dev | 96 % [92-100] | 83 % (5/6) | 0 % | 95 % [91-98] | 86 % [78-93] | 1,7 s / 6,7 s | 0,00033 |
| crag | dev | 94 % [88-99] | 83 % (5/6) | 0 % | 95 % [91-98] | 81 % [73-89] | 4,0 s / 12,6 s | 0,00043 |
| rag | test | 83 % [68-98] | 100 % (4/4) | 0 % | 96 % [92-99] | 74 % [59-89] | 1,6 s / 6,4 s | 0,00035 |
| crag | test | 83 % [68-98] | 100 % (4/4) | 6 % | 95 % [88-100] | 71 % [55-86] | 4,2 s / 10,1 s | 0,00050 |

- Recherche d'un point : citation exacte 100 %, correction 90 à 93 % (dev et test) ; fidélité 95 à 96 %.
- `crag` ajoute les garde-fous (évaluation des extraits, refus sur seuil sans appel LLM) pour environ +40 % de coût et +2,5 s de latence médiane.
- Comparaisons : correction 39 à 65 %, point de départ de la décomposition (ADR-0007). Résultats du pipeline final : README et ADR-0009.

## Agent hébergé Foundry

- Agent `asnr-rag-dev` (hosted, protocole Responses), déployé depuis le code source par `scripts/deploy_agent.py` ; le paquet n'embarque que l'exécution (sans PyMuPDF ni BeautifulSoup), testé par `tests/test_agent_package.py`.
- L'identité de l'agent reçoit `Search Index Data Reader`, `Cognitive Services OpenAI User` et `Monitoring Metrics Publisher` ; aucune clé.
- **Traces** : spans OpenTelemetry exportés vers l'Application Insights du projet (`invoke_agent`, `rag.question` avec refus, motif, citations, reformulation et tokens, `rag.decompose`, `rag.retrieve`, `rag.grade`, `rag.rewrite`, `rag.generate`, appels aux déploiements gpt-6-luna et text-embedding-3-small), vérifiés sur 5 requêtes.
- Appel : `AIProjectClient.get_openai_client(agent_name="asnr-rag-dev").responses.create(...)` ; lookup, comparaison et refus validés de bout en bout, 8 à 16 s à froid.
- Prod : `AZURE_ENV_NAME=prod`, même script, agent `asnr-rag-prod`.

## Coût

0,0003 à 0,0005 $ par question (LLM + embeddings) ; reranker dans le quota mensuel gratuit (1 000 requêtes), 1 à 2 requêtes par question ; juge 0,15 à 0,31 $ par variante et par split.
