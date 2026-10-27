# ADR-0004 : résultats d'évaluation, réglage du CRAG et agent hébergé Foundry

- **Statut** : accepté.
- **Contexte** : mesurer les variantes de recherche et le gain du CRAG (ADR-0002) sur le jeu de 50 questions (ADR-0003), puis publier le pipeline comme agent hébergé dans Foundry.

## Méthode

- Variantes : `keyword`, `vector`, `hybrid`, `hybrid_rerank` (recherche seule) ; `rag` (génération sans CRAG) ; `crag` (pipeline complet). Commande : `scripts/evaluate.py` ; résultats complets dans `data/eval/runs/` (commit, réglages, détail par question).
- Métriques déterministes : Hit@8, MRR, rappel, rappel et précision des citations (comparaison exacte des couples lettre/demande), refus justifiés, faux refus, latence p50/p95, tokens, coût (tarifs Azure Retail Prices, France Central, Standard global). Intervalle de confiance : bootstrap 95 %.
- Réglages (prompts de l'évaluateur et du générateur, seuil du reranker, délais) sur le split **dev** (30 questions). Le split **test** (20 questions) est mesuré une fois, sur le code figé (commit `0430359`).

## Résultats dev (30 questions)

| Variante | Hit@8 | MRR | Rappel | Rappel citations | Refus justifiés | Faux refus | p50 | $/question |
|---|---|---|---|---|---|---|---|---|
| keyword | 100 % | 0,91 | 93 % | | | | 0,04 s | 0 |
| vector | 92 % | 0,78 | 84 % | | | | 0,28 s | 0 |
| hybrid | 96 % | 0,86 | 90 % | | | | 0,37 s | 0 |
| hybrid_rerank | 100 % | 0,92 | 96 % | | | | 0,50 s | 0 |
| rag | 100 % | 0,92 | 96 % | 96 % [92-100] | 83 % [50-100] | 0 % | 1,9 s | 0,00033 |
| **crag** | 100 % | 0,92 | 96 % | 96 % [92-100] | **100 %** [100-100] | 0 % | 3,7 s | 0,00042 |

Enseignements :
- La recherche hybride avec reranker atteint Hit@8 100 % et le meilleur MRR ; les vecteurs seuls retrouvent moins bien les références exactes (92 %).
- Le CRAG porte les refus justifiés de 83 % à 100 % : les sujets plausibles mais absents du corpus (scores de reranker 1,92 à 2,53) sont écartés par l'évaluateur LLM.
- Précision des citations 88 % : la mesure compare aux preuves minimales du jeu ; les citations supplémentaires (synthèses, demandes voisines) la réduisent.

## Découpage par demande (request) contre découpage fixe (fixed), dev

Même pipeline, 30 questions dev, index `asnr-letters-fixed` (2 404 chunks de 1 000 caractères) contre `asnr-letters-request` (1 296 chunks).

| Découpage | Hit@8 | MRR | Rappel | Rappel citations (lettre + demande) | Refus justifiés (crag) | Faux refus (crag) |
|---|---|---|---|---|---|---|
| fixed | 96 % [88-100] | 0,79 | 93 % | 0 % (chunks sans numéro de demande) | 83 % | 4 % |
| **request** | **100 %** | **0,92** | **96 %** | **96 %** | **100 %** | **0 %** |

Le découpage par demande apporte les métadonnées `item_id` : c'est lui qui rend possible la citation exacte (lettre + demande), avec un MRR de +0,13 et 46 % de chunks en moins. Résultats : `data/eval/runs/dev-*@fixed.json`.

## Résultats test gelé (20 questions)

| Variante | Hit@8 | MRR | Rappel | Rappel citations | Refus justifiés | Faux refus | p50 | p95 | $/question |
|---|---|---|---|---|---|---|---|---|---|
| hybrid_rerank | 100 % | 0,69 | 88 % | | | | 0,51 s | 4,0 s | 0 |
| rag | 100 % | 0,69 | 88 % | 85 % [72-97] | 100 % | 0 % | 2,3 s | 5,3 s | 0,00036 |
| crag | 100 % | 0,69 | 88 % | 86 % [70-100] | 100 % | 6 % | 4,1 s | 9,9 s | 0,00051 |

Par type (crag, test) : recherche d'un point, rappel des citations 100 % (10 questions) ; comparaisons, rappel des citations 63 % [30-93] (6 questions) ; sans réponse 4/4 refusés.

## Réglages retenus (dev)

1. Évaluateur : un extrait de comparaison est pertinent dès qu'il concerne l'un des fournisseurs ou l'une des lettres comparés, sur le thème demandé.
2. Générateur : refus exact quand les extraits sont étrangers au sujet demandé.
3. Seuil du reranker : 2,0 (minimum des questions avec réponse sur le dev : 2,17).
4. Client LLM : délai 45 s, 2 reprises (une requête isolée avait duré 135 s).
5. Latence p95 du pipeline complet : 6,8 s (dev), 9,9 s (test).

## Agent hébergé Foundry

- Agent `asnr-rag-dev`, type hosted, protocole Responses, déployé depuis le code source (`scripts/deploy_agent.py`, paquet de 24 Ko, build distant Python 3.13), version active 2.
- L'identité de l'agent reçoit `Search Index Data Reader` et `Cognitive Services OpenAI User` : aucune clé.
- Appel : `AIProjectClient.get_openai_client(agent_name="asnr-rag-dev").responses.create(...)`. Lookup, comparaison et refus validés de bout en bout, 8 à 16 s à froid.
- Le paquet embarque uniquement l'exécution (sans PyMuPDF ni BeautifulSoup) ; test `tests/test_agent_package.py`.
- Environnement prod : `AZURE_ENV_NAME=prod`, même script, agent `asnr-rag-prod`.

## Coût

Environ 0,0004 à 0,0005 $ par question (LLM + embeddings) ; reranker sémantique dans le quota mensuel gratuit (1 000 requêtes), 1 à 2 requêtes par question.
