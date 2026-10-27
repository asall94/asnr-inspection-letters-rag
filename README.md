# Assistant de consultation des lettres de suite d'inspection de l'ASNR

Retrouver une demande ou une observation dans les lettres de suite d'inspection de l'ASNR (Services centraux d'EDF, 2024-2026) avec une **citation exacte** (n° de lettre + n° de demande), et **refuser de répondre sans preuve**. Pipeline RAG sur Azure, publié comme **agent hébergé Microsoft Foundry**.

## Résultats

Jeu de 50 questions (25 recherches d'un point, 15 comparaisons, 10 sans réponse), 30 en dev pour le réglage, 20 gelées pour la mesure finale. Intervalles de confiance bootstrap 95 %. Détail : [ADR-0004](docs/adr/0004-resultats-et-agent-heberge.md).

| Pipeline complet (CRAG) | Dev (30) | Test gelé (20) |
|---|---|---|
| Hit@8 des lettres et demandes attendues | 100 % | 100 % |
| Rappel des citations (lettre + demande) | 96 % [92-100] | 86 % [70-100] |
| Refus justifiés (questions sans réponse) | 100 % | 100 % |
| Latence p50 / p95 | 3,7 s / 6,8 s | 4,1 s / 9,9 s |
| Coût par question (LLM + embeddings) | 0,00042 $ | 0,00051 $ |

- **Recherche hybride + reranker** : Hit@8 100 % et MRR 0,92 sur le dev, contre 92 % et 0,78 pour les vecteurs seuls.
- **Découpage par demande** : MRR 0,92 contre 0,79 pour un découpage fixe, et porte le numéro de demande qui rend la citation exacte possible.
- **CRAG** : refus justifiés de 83 % à 100 % sur le dev (sujets plausibles mais absents du corpus écartés).
- **Citations rendues par le code** depuis les métadonnées de l'index : un couple (lettre, demande) cité existe toujours.

## Fonctionnement

```
PDF -> extraction (PyMuPDF) -> un chunk par demande/observation + métadonnées
    -> embeddings (Foundry, text-embedding-3-small) -> index Azure AI Search
question -> recherche hybride (mots-clés + vecteurs) + reranker sémantique
         -> CRAG : évaluation des extraits, une reformulation au plus, sinon refus
         -> génération (gpt-6-luna) ; citations rendues par le code depuis les métadonnées
```

- Azure uniquement : Microsoft Foundry (modèles, agent hébergé) et Azure AI Search. Authentification Entra ID (`DefaultAzureCredential`) et rôles RBAC, sans clé.
- Variantes (découpage, mode de recherche, reranker, CRAG) réglées dans [config/settings.yaml](config/settings.yaml) et comparées par `scripts/evaluate.py`.
- Traçage OpenTelemetry de chaque étape (`rag.retrieve`, `rag.grade`, `rag.rewrite`, `rag.generate`).
- Infrastructure Terraform dev/prod dans [infra/](infra/).
- Décisions chiffrées : [docs/adr/](docs/adr/). Procédure complète pour reproduire l'environnement : [docs/modop.txt](docs/modop.txt).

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

## Démarrage rapide

```powershell
python -m venv .venv; .venv\Scripts\python -m pip install -r requirements.txt
python scripts\build_corpus.py --download   # liste + PDF (pause de 10 s imposée par asnr.fr)
python -m pytest tests -q
python scripts\ingest.py                    # embeddings + index (az login et .env)
python scripts\ask.py                       # session interactive
python scripts\evaluate.py                  # métriques sur le split dev
```

## Données et mentions légales

Les lettres sont publiées par l'ASNR sur [asnr.fr](https://www.asnr.fr) ; voir ses [mentions légales](https://www.asnr.fr/mentions-legales) pour les conditions de réutilisation. Le dépôt contient la liste des lettres ([data/corpus.csv](data/corpus.csv)) et le script de téléchargement ; les PDF restent hors dépôt. La licence MIT du dépôt couvre le code ; les lettres relèvent de l'ASNR.
