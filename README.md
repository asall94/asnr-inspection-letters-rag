# Assistant de consultation des lettres de suite d'inspection de l'ASNR

Retrouver une demande ou une observation dans les lettres de suite d'inspection de l'ASNR (Services centraux d'EDF, 2024-2026) avec une **citation exacte** (n° de lettre + n° de demande), et **refuser de répondre sans preuve**. Pipeline RAG sur Azure, publié comme **agent hébergé Microsoft Foundry**.

## Résultats

Jeu de 50 questions (25 recherches d'un point, 15 comparaisons, 10 sans réponse), 30 en dev pour le réglage, 20 gelées pour la mesure finale. Intervalles de confiance bootstrap 95 %. Juge LLM `gpt-6-sol`, distinct du générateur, contrôlé par des témoins ([ADR-0005](docs/adr/0005-juge-llm-et-vectoriseur.md)). Détail : [ADR-0004](docs/adr/0004-resultats-et-agent-heberge.md).

| Pipeline complet (CRAG + décomposition des comparaisons) | Dev (30) | Test gelé (20) |
|---|---|---|
| Hit@8 des lettres et demandes attendues | 100 % | 100 % |
| Rappel des citations (lettre + demande) | 93 % [87-99] | 92 % [82-100] |
| Fidélité aux sources (juge) | 94 % [89-97] | 95 % [88-99] |
| Correction vs réponse de référence (juge) | 88 % [80-96] | 84 % [71-95] |
| Refus justifiés (questions sans réponse) | 83 % (5/6) | 100 % (4/4) |
| Latence p50 / p95 | 4,9 s / 14,5 s | 5,4 s / 14,2 s |
| Coût par question (LLM + embeddings) | 0,00050 $ | 0,00060 $ |

- **Recherche d'un point** : citation exacte (lettre + demande) à 100 % et correction de 88 à 93 % sur le dev et le test.
- **Comparaisons** : la décomposition par lettre ou fournisseur porte la correction de 55 % à 79 % sur 15 questions (test gelé : 39 % à 76 %) et supprime les faux refus ([ADR-0007](docs/adr/0007-decomposition-des-comparaisons.md), avant/après dans [docs/ameliorations.txt](docs/ameliorations.txt)).
- **Recherche hybride + reranker** : Hit@8 100 % et MRR 0,92 sur le dev, contre 92 % et 0,78 pour les vecteurs seuls.
- **Découpage par demande** : MRR 0,92 contre 0,79 pour un découpage fixe, et porte le numéro de demande qui rend la citation exacte possible.
- **Fidélité** : 95 % des affirmations sont soutenues par les extraits, et chaque affirmation est vérifiable par sa citation.
- **Évaluations natives Foundry** : Groundedness 4,7 à 4,8 sur 5, Relevance 4,4 à 4,6 sur 5, Response Completeness 4,4 à 4,5 sur 5, calculées par les évaluateurs intégrés du projet et consultables dans son onglet Évaluation ([ADR-0005](docs/adr/0005-juge-llm-et-vectoriseur.md)).
- **Citations rendues par le code** depuis les métadonnées de l'index : un couple (lettre, demande) cité existe toujours.
- **Garde-fous anti-injection** ([ADR-0006](docs/adr/0006-garde-fous-injection.md)) : écran déterministe EN + FR avant tout appel (0 faux positif sur les 50 questions et les 1 296 chunks), garde-fou de modèle Foundry (Prompt Shields), barrière CRAG, règles du générateur. 20 cas adverses défendus sur 20 ; la charge LLM de ces cas passe de 33 k à 5 k tokens.

## Fonctionnement

```
PDF -> extraction (PyMuPDF) -> un chunk par demande/observation + métadonnées
    -> embeddings (Foundry, text-embedding-3-small) -> index Azure AI Search
question -> recherche hybride (mots-clés + vecteurs) + reranker sémantique
         -> CRAG : évaluation des extraits, une reformulation au plus, sinon refus
         -> génération (gpt-6-luna) ; citations rendues par le code depuis les métadonnées
```

- Azure uniquement : Microsoft Foundry (modèles, agent hébergé) et Azure AI Search. Authentification Entra ID (`DefaultAzureCredential`) et rôles RBAC, sans clé. L'index porte un vectoriseur (requêtes texte vectorisées par le service).
- Variantes (découpage, mode de recherche, reranker, CRAG) réglées dans [config/settings.yaml](config/settings.yaml) et comparées par `scripts/evaluate.py`.
- Traçage OpenTelemetry de chaque étape (`rag.decompose`, `rag.retrieve`, `rag.grade`, `rag.rewrite`, `rag.generate`), exporté par l'agent hébergé vers Application Insights.
- Infrastructure Terraform dev/prod dans [infra/](infra/).
- Décisions chiffrées : [docs/adr/](docs/adr/). Reproduction de l'environnement Azure : [infra/](infra/) (Terraform, dev et prod).

## Agent hébergé Foundry

```powershell
python scripts\deploy_agent.py     # empaquette, déploie une version, accorde les rôles, teste
```

```python
from azure.ai.projects import AIProjectClient
from azure.identity import DefaultAzureCredential

project = AIProjectClient(endpoint=FOUNDRY_PROJECT_ENDPOINT, credential=DefaultAzureCredential())
project.get_openai_client(agent_name="asnr-rag-dev").responses.create(input="Que demande la demande II.2 de la lettre INSSN-DEP-2025-0363 ?")
```

## Démo publique sans invitation

**https://asnrrag.z28.web.core.windows.net/** : une zone de question (5 questions par visiteur et par jour, réglables par variable d'environnement), 4 exemples enregistrés toujours affichés, des sources cliquables (le passage cité s'ouvre dans une fenêtre, demande en surbrillance), un bouton « Copier la réponse » et un lien vers l'accès complet Foundry sur invitation. La page appelle une Azure Function qui interroge l'agent hébergé avec sa propre identité managée ([ADR-0008](docs/adr/0008-acces-public-plafonne.md)).

```powershell
python scripts\build_demo_examples.py   # enregistre les réponses d'exemple depuis l'agent déployé
python scripts\deploy_public_api.py     # fonction, rôles, CORS, plafonds lus dans .env ; --settings-only pour changer les plafonds
python scripts\deploy_site.py           # publie la page
```

## Démarrage rapide

```powershell
python -m venv .venv; .venv\Scripts\python -m pip install -r requirements.txt
python scripts\build_corpus.py --download   # liste + PDF (pause de 10 s imposée par asnr.fr)
python -m pytest tests -q
python scripts\ingest.py                    # embeddings + index (az login et .env)
python scripts\ask.py                       # session interactive
python scripts\evaluate.py                  # métriques sur le split dev
python scripts\evaluate.py --variants rag,crag --judge   # + juge LLM (fidélité, correction)
python scripts\evaluate_injection.py        # 20 cas d'injection de prompt, verdict déterministe
python scripts\foundry_eval.py --split test # évaluateurs natifs Foundry (Groundedness, Relevance, Completeness)
```

## Données et mentions légales

Les lettres sont publiées par l'ASNR sur [asnr.fr](https://www.asnr.fr) ; voir ses [mentions légales](https://www.asnr.fr/mentions-legales) pour les conditions de réutilisation. Le dépôt contient la liste des lettres ([data/corpus.csv](data/corpus.csv)) et le script de téléchargement ; les PDF restent hors dépôt. La licence MIT du dépôt couvre le code ; les lettres relèvent de l'ASNR.
