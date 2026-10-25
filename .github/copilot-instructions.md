# Instructions pour Copilot — asnr-inspection-letters-rag

Assistant RAG de consultation des lettres de suite d'inspection de l'ASNR (corpus : Services centraux d'EDF, 2024-2026). Cible : citations exactes (n° de lettre + n° de demande), refus sans preuve.

## Architecture
- Azure uniquement : Foundry (modèles, agent, traces, évaluations), Azure AI Search (index hybride + reranker sémantique), Blob optionnel.
- Python 3.12, code dans `src/asnr_rag/`, scripts d'entrée dans `scripts/`, tests dans `tests/`, décisions dans `docs/adr/`, infrastructure en Terraform dans `infra/`.
- Un module = une responsabilité : `extract` (PDF -> blocs), `chunking` (blocs -> chunks), `index` (schéma et chargement), `embeddings` et `llm` (appels Foundry), `retrieval` (question -> chunks), `crag` (évaluation, reformulation, génération, citations), `pipeline` (assemblage), puis `evaluation`.
- Les choix sont pilotés par `config/settings.yaml` (`chunking_mode`, `retrieval_mode`, `semantic_reranker`, `crag_enabled`) pour comparer les variantes sans changer le code.

## Règles
- Aucune clé ni secret : `DefaultAzureCredential` + RBAC. Noms de ressources et endpoints via variables d'environnement, jamais en dur.
- Les PDF ne sont jamais versionnés (`data/raw/` est ignoré). Seuls `data/corpus.csv` et les scripts de téléchargement le sont.
- Respecter le `Crawl-delay: 10` de asnr.fr et citer la source (mentions légales de l'ASNR).
- Le n° de lettre vient du texte du PDF, jamais du nom de fichier. Les fichiers sont nommés par `doc_id`.
- Versions figées dans `requirements.txt` (certaines fonctions Foundry sont en préversion).
- Environnements : suffixe `-dev` / `-prod` partout (`rg-asnr-rag-dev`, ...). Les noms de déploiement de modèle sont identiques entre environnements.
- Toute décision structurante donne un ADR chiffré dans `docs/adr/`.
- `docs/modop.txt` est le mode opératoire de référence (reproductible, réutilisable pour d'autres projets similaires) : le mettre à jour à chaque changement d'étape, de commande ou d'état du projet.

## Évaluation
- 50 questions : 25 recherche d'un point, 15 comparaison, 10 sans réponse. 30 en dev, 20 gelées pour les chiffres du README.
- Métriques standards (Hit Rate, MRR, précision des citations par comparaison exacte) avant les métriques LLM. Le juge LLM est un autre modèle que le générateur.
- Mesurer latence et coût par requête.

## Style
- Code concis et expert.
- Tests `pytest` ; les tests sur PDF réels sont ignorés si `data/raw/` est absent.
- Documentation en français, directe et sans verbillage/remplissage.