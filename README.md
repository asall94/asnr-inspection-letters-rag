# Assistant de consultation des lettres de suite d'inspection de l'ASNR

> Statut : en cours (V1). Les résultats chiffrés de l'évaluation seront ajoutés ici.

Retrouver une demande ou une observation dans les lettres de suite d'inspection de l'ASNR (Services centraux d'EDF, 2024-2026), avec une **citation exacte** (n° de lettre + n° de demande), et **refuser de répondre sans preuve**.

## Fonctionnement

```
PDF -> extraction (PyMuPDF) -> un chunk par demande/observation + métadonnées
    -> embeddings (Foundry, text-embedding-3-small) -> index Azure AI Search
question -> recherche hybride (mots-clés + vecteurs) + reranker sémantique
         -> CRAG : évaluation des extraits, une reformulation au plus, sinon refus
         -> génération (gpt-6-luna) ; citations rendues par le code depuis les métadonnées
```

- Azure uniquement : Microsoft Foundry (modèles, traces) et Azure AI Search. Aucune clé : `DefaultAzureCredential` (Entra ID).
- Les variantes à comparer (découpage, mode de recherche, reranker, CRAG) se règlent dans [config/settings.yaml](config/settings.yaml).
- Décisions et mesures : [docs/adr/](docs/adr/). Procédure complète pour reproduire l'environnement : [docs/modop.txt](docs/modop.txt).

## Démarrage rapide

```powershell
pip install -r requirements.txt
python scripts\build_corpus.py --download   # liste + PDF (pause de 10 s imposée par asnr.fr)
python -m pytest tests -q
python scripts\ingest.py                    # embeddings + index (nécessite az login et le .env)
python scripts\ask.py                       # session interactive
```

## Données et mentions légales

Les lettres sont publiées par l'ASNR sur [asnr.fr](https://www.asnr.fr) ; voir ses [mentions légales](https://www.asnr.fr/mentions-legales) pour les conditions de réutilisation. Les PDF ne sont **pas** versionnés : le dépôt contient la liste des lettres ([data/corpus.csv](data/corpus.csv)) et le script de téléchargement. La licence MIT du dépôt couvre le code, pas les lettres de l'ASNR.
