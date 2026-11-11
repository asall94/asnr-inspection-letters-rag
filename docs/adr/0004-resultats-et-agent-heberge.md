# ADR-0004 : résultats d'évaluation, réglage du CRAG et agent hébergé Foundry

- **Statut** : accepté.
- **Contexte** : mesurer les variantes de recherche et de génération (ADR-0002) sur le jeu de 50 questions (ADR-0003), avec le juge LLM (ADR-0005), puis publier le pipeline comme agent hébergé dans Foundry.

## Méthode

- Variantes : `keyword`, `vector`, `hybrid`, `hybrid_rerank` (recherche seule) ; `rag` (génération sans CRAG) ; `crag` (pipeline complet). Commande : `scripts/evaluate.py` ; résultats complets dans `data/eval/runs/` (commit, réglages, détail par question).
- Métriques calculées par le code : Hit@8, MRR, rappel, rappel et précision des citations (comparaison exacte des couples lettre/demande), refus justifiés, faux refus, latence p50/p95, tokens, coût (tarifs Azure Retail Prices, France Central, Standard global). Métriques du juge : fidélité aux sources et correction (ADR-0005). Intervalle de confiance : bootstrap 95 %.
- Réglages (prompts de l'évaluateur et du générateur, seuil du reranker, délais) sur le split **dev** (30 questions). Le split **test** (20 questions) est mesuré sur le code figé de chaque version : V1 (commit `eb34f14`, tableaux ci-dessous) et V2 avec décomposition des comparaisons (ADR-0007). Aucun réglage n'est fait sur le test.

## Recherche seule, dev (30 questions)

| Variante | Hit@8 | MRR | Rappel | p50 |
|---|---|---|---|---|
| keyword | 100 % | 0,91 | 93 % | 0,04 s |
| vector | 92 % | 0,78 | 84 % | 0,28 s |
| hybrid | 96 % | 0,86 | 90 % | 0,37 s |
| **hybrid_rerank** | **100 %** | **0,92** | **96 %** | 0,50 s |

La recherche hybride avec reranker atteint Hit@8 100 % et le meilleur MRR ; les vecteurs seuls retrouvent moins bien les références exactes (92 %).

## Pipeline complet, dev (30 questions)

| Variante | Rappel citations | Refus justifiés | Faux refus | Fidélité | Correction | p50 / p95 | $/question |
|---|---|---|---|---|---|---|---|
| rag | 96 % [92-100] | 83 % (5/6) | 0 % | 95 % [91-98] | 86 % [78-93] | 1,7 s / 6,7 s | 0,00033 |
| crag | 94 % [88-99] | 83 % (5/6) | 0 % | 95 % [91-98] | 81 % [73-89] | 4,0 s / 12,6 s | 0,00043 |

## Pipeline complet, test gelé (20 questions)

| Variante | Rappel citations | Refus justifiés | Faux refus | Fidélité | Correction | p50 / p95 | $/question |
|---|---|---|---|---|---|---|---|
| hybrid_rerank (recherche seule) | | | | | | 0,5 s / 4,0 s | 0 |
| rag | 83 % [68-98] | 100 % (4/4) | 0 % | 96 % [92-99] | 74 % [59-89] | 1,6 s / 6,4 s | 0,00035 |
| crag | 83 % [68-98] | 100 % (4/4) | 6 % | 95 % [88-100] | 71 % [55-86] | 4,2 s / 10,1 s | 0,00050 |

La recherche atteint Hit@8 100 % sur le dev et sur le test (MRR 0,92 et 0,69).

Par type, test, `crag` :

| Type | n | Rappel citations | Fidélité | Correction |
|---|---|---|---|---|
| recherche d'un point | 10 | 100 % | 95 % | 91 % |
| comparaison | 6 | 55 % [25-85] | 96 % | 39 % [20-60] |
| sans réponse | 4 | refus 4/4 | | |

Enseignements :
- La recherche d'un point est le cas d'usage maîtrisé : citation exacte à 100 %, correction de 90 à 93 % sur le dev et le test.
- La fidélité aux sources vaut 95 à 96 % pour `rag` et `crag` : chaque affirmation est ancrée dans les extraits.
- `rag` et `crag` donnent des refus justifiés et une fidélité équivalents sur ces 30 + 20 questions ; `crag` ajoute les garde-fous (évaluation des extraits, refus sur seuil du reranker sans appel LLM) pour environ +40 % de coût et +2,5 s de latence médiane.
- Les comparaisons (plusieurs lettres) portent le potentiel de progression en V1 : correction 39 à 65 %. Le juge liste les faits attendus et absents de la réponse, ce qui a orienté la décomposition par lettre ou fournisseur (ADR-0007 : correction 55 % → 79 % sur 15 comparaisons).
- Précision des citations 71 à 90 % : la mesure compare aux preuves minimales du jeu ; les citations supplémentaires (synthèses, demandes voisines) la réduisent.

## Découpage par demande (request) contre découpage fixe (fixed), dev

Même pipeline `crag`, 30 questions dev, index `asnr-letters-fixed` (2 404 chunks de 1 000 caractères) contre `asnr-letters-request` (1 296 chunks).

| Découpage | Hit@8 | MRR | Rappel | Rappel citations (lettre + demande) | Faux refus |
|---|---|---|---|---|---|
| fixed | 96 % [88-100] | 0,79 | 93 % | 0 % (chunks sans numéro de demande) | 4 % |
| **request** | **100 %** | **0,92** | **96 %** | **94 %** | **0 %** |

Le découpage par demande apporte les métadonnées `item_id` : c'est lui qui rend possible la citation exacte (lettre + demande), avec un MRR de +0,13 et 46 % de chunks en moins. Résultats : `data/eval/runs/dev-*@fixed.json`.

## Réglages retenus (dev)

1. Évaluateur : un extrait de comparaison est pertinent dès qu'il concerne l'un des fournisseurs ou l'une des lettres comparés, sur le thème demandé.
2. Générateur : refus exact quand les extraits sont étrangers au sujet demandé.
3. Seuil du reranker : 2,0 (minimum des questions avec réponse sur le dev : 2,17).
4. Client LLM : délai 45 s, 2 reprises (une requête isolée avait duré 135 s).

## Agent hébergé Foundry

- Agent `asnr-rag-dev`, type hosted, protocole Responses, déployé depuis le code source (`scripts/deploy_agent.py`, paquet de 24 Ko, build distant Python 3.13).
- L'identité de l'agent reçoit `Search Index Data Reader`, `Cognitive Services OpenAI User` et `Monitoring Metrics Publisher` : aucune clé.
- **Traces** : l'agent exporte ses spans OpenTelemetry vers l'Application Insights du projet (variable de connexion transmise au déploiement, export authentifié par l'identité de l'agent). Vérifié sur 5 requêtes : `invoke_agent`, `rag.question` (attributs : refus, motif, citations, reformulation, tokens), `rag.decompose`, `rag.retrieve`, `rag.grade`, `rag.rewrite`, `rag.generate` et les appels aux déploiements gpt-6-luna et text-embedding-3-small ; un refus par l'écran d'injection apparaît à 0 ms.
- Appel : `AIProjectClient.get_openai_client(agent_name="asnr-rag-dev").responses.create(...)`. Lookup, comparaison et refus validés de bout en bout, 8 à 16 s à froid.
- Le paquet embarque uniquement l'exécution (sans PyMuPDF ni BeautifulSoup) ; test `tests/test_agent_package.py`.
- Environnement prod : `AZURE_ENV_NAME=prod`, même script, agent `asnr-rag-prod`.
- Index `asnr-letters-request` partagé par l'agent hébergé et l'agent du portail ; il porte un vectoriseur (ADR-0005) qui donne la recherche hybride à l'agent du portail.

## Coût

Environ 0,0003 à 0,0005 $ par question (LLM + embeddings) ; reranker sémantique dans le quota mensuel gratuit (1 000 requêtes), 1 à 2 requêtes par question. Juge : 0,15 à 0,31 $ par variante et par split.
