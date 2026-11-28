# ADR-0001 : extraction PDF et découpage par demande

- **Statut** : accepté
- **Contexte** : 125 lettres de suite (Services centraux d'EDF, 2023-2026), texte natif, aucun scan.

## Décisions

1. **PyMuPDF (blocs)** : texte natif, gratuit et reproductible ; en-têtes et pieds de page retirés par motifs.
2. **Un chunk par demande ou observation**, précédé du constat qui la motive (2 500 caractères au plus). Un bloc PDF à plusieurs demandes est coupé à chaque étiquette : une citation `II.1` couvre exactement la demande `II.1`. Métadonnées : `letter_ref`, `inspection_date`, `site`, `title`, `section`, `item_id`, `item_type`, `page`.
3. **Numéro de lettre lu dans le texte du PDF**, jamais dans le nom de fichier ; fichiers nommés par `doc_id`. Une lettre republiée garde sa version la plus récente.
4. **Baseline** `chunking_mode: fixed` (1 000 caractères, recouvrement 150), réglable dans `config/settings.yaml`, pour mesurer le gain du découpage par demande (ADR-0004).

## Résultat

1 296 chunks : 625 demandes, 240 observations, 35 constats, 233 synthèses, 163 sections libres ; 2 lettres sans structure sont découpées par taille. 86 chunks sur 765 regroupaient plusieurs demandes avant la coupe par étiquette ; 21 gardent une seconde étiquette, reprise dans leur contexte.
