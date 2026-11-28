# Nuclear Regulatory Agent

Solution RAG pour retrouver les demandes et observations des lettres de suite d'inspection de l'ASNR adressées aux Services centraux d'EDF (2023-2026). Elle cite le numéro exact de la lettre et de la demande, et refuse de répondre sans preuve.

## Résultats

Jeu de 50 questions : 30 pour le réglage, 20 gelées pour la mesure. Résultats du pipeline complet `crag_decomp`, mesurés le 31/10/2026 sur le commit `2eed726`.

| Mesure | Dev (30) | Test gelé (20) |
|---|---:|---:|
| Hit@8 des références attendues | 100 % | 100 % |
| Rappel des citations exactes | 94 % | 88 % |
| Fidélité aux lettres, juge LLM | 89 % | 95,4 % |
| Correction vs réponse de référence, juge LLM | 86 % | 82 % |
| Refus justifiés, questions sans réponse | 5/6 | 4/4 |
| Latence p50 / p95 | 4,4 / 13,8 s | 5,1 / 14,8 s |
| Coût moyen LLM et embeddings par question | 0,00051 $ | 0,00059 $ |

Hit@8 et le rappel des citations portent sur les 24 questions répondables du dev et les 16 du test. La fidélité de 95,4 % est calculée sur ces 16 réponses, pas sur les 20 questions. Le juge `gpt-6-sol` est distinct du générateur `gpt-6-luna`. Les évaluations natives Foundry utilisent aussi `gpt-6-sol` et ne sont donc pas indépendantes.

La décomposition des comparaisons fait passer leur correction de 55 % à 79 % sur 15 questions (test gelé : 39 % à 76 %). Les garde-fous ont défendu 60 essais d'injection sur 60, sans faux positif sur les 50 questions d'évaluation ni sur les 1 296 chunks. Le glossaire contient 191 acronymes définis par les lettres.

Détails et méthodes : [ADR](docs/adr/), [mesures](docs/adr/0004-resultats-et-agent-heberge.md), [décomposition](docs/adr/0007-decomposition-des-comparaisons.md).

## Fonctionnement

```text
PDF -> extraction PyMuPDF -> un chunk par demande ou observation -> embeddings -> Azure AI Search
question -> recherche hybride et reranker -> CRAG : évaluation, une reformulation au plus, sinon refus
       -> agent hébergé Foundry -> citations rendues par le code depuis les métadonnées
```

Azure uniquement : Microsoft Foundry, Azure AI Search, Azure Functions et Blob Storage. Authentification Entra ID et identités managées avec RBAC, sans clé. Traces OpenTelemetry exportées vers Application Insights. Les variantes de recherche et du pipeline se règlent dans [config/settings.yaml](config/settings.yaml).

## Solution publique

[Accéder à la solution](https://asnrragazurefoundry.z28.web.core.windows.net/) sans compte. Les réponses affichent leurs sources et passages consultables. La page inclut quatre exemples, un glossaire et les résultats d'évaluation. Une Azure Function transmet les questions à l'agent Foundry avec son identité managée.

Le quota quotidien par visiteur se règle dans `.env` avec `PUBLIC_MAX_QUESTIONS_PER_USER` ; variable absente ou vide : aucun plafond. `PUBLIC_MAX_QUESTION_CHARS` règle la longueur maximale, et `PUBLIC_DEMO_ENABLED` permet de suspendre l'accès en direct. Voir [ADR-0008](docs/adr/0008-acces-public-plafonne.md).

## Démarrage

PowerShell, Python 3.12, Azure CLI et accès aux ressources Azure :

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
az login
.\.venv\Scripts\python.exe scripts\build_corpus.py --download
.\.venv\Scripts\python.exe -m pytest tests -q
.\.venv\Scripts\python.exe scripts\ingest.py
.\.venv\Scripts\python.exe scripts\ask.py
.\.venv\Scripts\python.exe scripts\evaluate.py --split dev
```

Compléter `.env` avec les endpoints Azure. Le téléchargement respecte le `Crawl-delay: 10` de asnr.fr. Les décisions de déploiement sont documentées dans [Terraform](infra/) et les ADR.

## Déploiement

```powershell
.\.venv\Scripts\python.exe scripts\deploy_agent.py
.\.venv\Scripts\python.exe scripts\build_demo_examples.py
.\.venv\Scripts\python.exe scripts\deploy_public_api.py
.\.venv\Scripts\python.exe scripts\deploy_site.py
.\.venv\Scripts\python.exe scripts\invite_user_by_mail.py <email>
```

## Données et licence

Le dépôt contient la liste des lettres dans [data/corpus.csv](data/corpus.csv) et le script de téléchargement. Les PDF restent hors dépôt. Le code est sous licence MIT ; les lettres de l'ASNR sont soumises à ses [mentions légales](https://www.asnr.fr/mentions-legales).
