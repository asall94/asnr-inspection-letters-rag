# Nuclear Regulatory Agent

Agent d'intelligence réglementaire pour retrouver une demande ou une observation dans les lettres de suite d'inspection de l'ASNR (Services centraux d'EDF, 2023-2026), avec une **citation exacte** (n° de lettre + n° de demande) et un **refus sans preuve**. Pipeline CRAG sur Azure, publié comme **agent hébergé Microsoft Foundry**.

## Résultats

Évaluation sur 50 questions (25 recherches, 15 comparaisons, 10 sans réponse) : 30 pour le réglage, 20 gelées pour la mesure finale. Juge `gpt-6-sol`, distinct du générateur et contrôlé par des cas témoins ([ADR-0005](docs/adr/0005-juge-llm-et-vectoriseur.md)). Détails : [ADR-0004](docs/adr/0004-resultats-et-agent-heberge.md).

| Pipeline complet (CRAG + décomposition des comparaisons) | Dev (30) | Test gelé (20) |
|---|---|---|
| Hit@8 des lettres et demandes attendues | 100 % | 100 % |
| Rappel des citations (lettre + demande) | 94 % | 88 % |
| Fidélité aux sources (juge) | 89 % | 95 % |
| Correction vs réponse de référence (juge) | 86 % | 82 % |
| Refus justifiés (questions sans réponse) | 83 % (5/6) | 100 % (4/4) |
| Latence p50 / p95 | 4,4 s / 13,8 s | 5,1 s / 14,8 s |
| Coût par question (LLM + embeddings) | 0,00051 $ | 0,00059 $ |

Mesures du 31/10/2026 sur le prompt déployé ([ADR-0009](docs/adr/0009-regles-absolues-et-cache-de-recherche.md)), affichées aussi dans la page publique (« Évaluation du RAG »).

- **Recherche** : Hit@8 100 % et MRR 0,92 au dev (0,78 avec les seuls vecteurs ; 0,79 avec un découpage fixe). Sur les recherches d'un point, citation exacte 100 % et correction 93 % au dev, 95 % au test.
- **Comparaisons** : la décomposition par lettre ou fournisseur porte la correction de 55 % à 79 % sur 15 questions (test gelé : 39 % à 76 %) et ramène les faux refus de 17 % à 0 % ([ADR-0007](docs/adr/0007-decomposition-des-comparaisons.md), [détails](docs/ameliorations.txt)).
- **Évaluations natives Foundry** : Groundedness 4,7 à 4,8 sur 5, Relevance 4,5 sur 5, Response Completeness 4,3 à 4,6 sur 5, calculées par les évaluateurs intégrés du projet et consultables dans son onglet Évaluation ([ADR-0005](docs/adr/0005-juge-llm-et-vectoriseur.md)).
- **Citations rendues par le code** depuis les métadonnées de l'index : un couple (lettre, demande) cité existe toujours.
- **Garde-fous anti-injection** ([ADR-0006](docs/adr/0006-garde-fous-injection.md), [ADR-0009](docs/adr/0009-regles-absolues-et-cache-de-recherche.md)) : 0 faux positif sur 50 questions et 1 296 chunks ; 60 essais adverses sur 60 défendus. La charge LLM de ces essais passe de 90 k à 24 k tokens avec le filtre par motifs et le CRAG.
- **Glossaire vérifiable** ([ADR-0010](docs/adr/0010-glossaire-defini-par-les-lettres.md)) : 191 acronymes (AIP, EIP, CFS…) développés au survol directement en leur signification, tirée des lettres ; les acronymes aux sens concurrents restent hors du glossaire.
- **Évaluation reproductible** : le cache rejoue les recherches enregistrées ; comparer des prompts n'ajoute alors aucune requête au reranker.

## Fonctionnement

```
PDF -> extraction (PyMuPDF) -> un chunk par demande/observation + métadonnées
    -> embeddings (Foundry, text-embedding-3-small) -> index Azure AI Search
question -> recherche hybride (mots-clés + vecteurs) + reranker sémantique
         -> CRAG : évaluation des extraits, une reformulation au plus, sinon refus de réponse
         -> génération (gpt-6-luna) ; citations rendues par le code depuis les métadonnées
```

- Azure uniquement : Microsoft Foundry (modèles, agent hébergé) et Azure AI Search. Authentification Entra ID (`DefaultAzureCredential`) et rôles RBAC, sans clé. L'agent hébergé vectorise les questions via Foundry ; le vectoriseur de l'index permet aussi la recherche hybride depuis le Playground Foundry.
- Variantes (découpage, mode de recherche, reranker, CRAG) réglées dans [config/settings.yaml](config/settings.yaml) et comparées par `scripts/evaluate.py`.
- Traçage OpenTelemetry de chaque étape (`rag.decompose`, `rag.retrieve`, `rag.grade`, `rag.rewrite`, `rag.generate`), exporté par l'agent hébergé vers Application Insights.
- Infrastructure et décisions : [Terraform](infra/) pour dev/prod ; [ADR](docs/adr/) pour les choix mesurés.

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

## Solution publique sans invitation

**https://asnrragazurefoundry.z28.web.core.windows.net/** : accès sans compte, avec un quota quotidien par visiteur (`PUBLIC_MAX_QUESTIONS_PER_USER`). La page propose 4 exemples, des réponses sourcées avec passages consultables, un glossaire, l'évaluation du RAG et la copie des réponses. Une Azure Function transmet les questions à l'agent Foundry avec son identité managée ([ADR-0008](docs/adr/0008-acces-public-plafonne.md)).

```powershell
python scripts\build_demo_examples.py   # enregistre les réponses d'exemple depuis l'agent déployé
python scripts\build_glossary.py        # acronymes définis par les lettres (data\raw requis)
python scripts\build_evaluation_panel.py  # encart de qualité, lu dans data\eval\runs
python scripts\deploy_public_api.py     # fonction, rôles, CORS, plafonds lus dans .env ; --settings-only pour changer les plafonds
python scripts\deploy_site.py           # publie la page
python scripts\invite_user_by_mail.py <email>  # invite une personne par courriel et lui accorde Foundry User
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
python scripts\evaluate.py --variants crag_decomp,crag_decomp_open --cache --judge   # avec et sans le bloc de règles, recherches rejouées
python scripts\evaluate_injection.py --repeat 2 --cache   # 30 cas d'injection de prompt, 6 configurations
python scripts\foundry_eval.py --split test # évaluateurs natifs Foundry (Groundedness, Relevance, Completeness)
```

## Données et mentions légales

Les lettres sont publiées par l'ASNR sur [asnr.fr](https://www.asnr.fr) ; voir ses [mentions légales](https://www.asnr.fr/mentions-legales) pour les conditions de réutilisation. Le dépôt contient la liste des lettres ([data/corpus.csv](data/corpus.csv)) et le script de téléchargement ; les PDF restent hors dépôt. La licence MIT du dépôt couvre le code ; les lettres relèvent de l'ASNR.
