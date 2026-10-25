# ADR-0001 : extraction PDF et découpage par demande

- **Statut** : accepté (à confirmer par les mesures d'évaluation)
- **Contexte** : 125 lettres de suite (Services centraux d'EDF, 2024-2026), 780 pages, texte natif, aucun scan.

## Décisions

1. **Extraction avec PyMuPDF (blocs), pas Document Intelligence.** Texte natif, une colonne, peu de tableaux : un extracteur local est gratuit, déterministe et reproductible. En-têtes et pieds de page retirés par motifs.
2. **Un chunk par demande ou observation**, précédé du constat qui la motive (contexte plafonné à 2 500 caractères ; le texte plus ancien reste indexé comme chunk de section). Métadonnées : `letter_ref`, `inspection_date`, `site`, `title`, `section`, `item_id`, `item_type`, `page`.
3. **Le numéro de lettre est lu dans le corps du PDF**, pas dans le nom de fichier : 1 référence correspond à 2 PDF distincts, un fichier est nommé « Lettre de suite publiée », un autre contient une référence avec un espace. Les PDF sont nommés par `doc_id` (identifiant de téléchargement du site).
4. **Baseline** `chunking_mode: fixed` (1 000 caractères, recouvrement 150) pour mesurer le gain du découpage par demande.

## Constats sur le corpus (tests sur les 125 lettres)

- 1 165 chunks après dédoublonnage : environ 520 demandes, 214 observations, 31 constats, 235 synthèses, 170 sections libres.
- Formats d'étiquettes rencontrés : `Demande II.1`, `Demande n°A-1`, `Demande d'action complémentaire II.3`, `Demande de compléments N°II.2`, `Constat n° III.1` (sans deux-points), `II.5. Je vous demande…`, `Demande n°1`.
- 2 lettres sans aucune structure : repli par taille (`section: unstructured`).
- Numéro de lettre : référence d'inspection du texte si elle est valide (préfixe INSSN, INSNP ou CODEP, pas de numéro 0000) ; faute connue `INSNN` corrigée en `INSSN` ; à défaut la « Référence courrier » du texte ; en dernier recours le nom de fichier.
- Une lettre republiée sous la même référence (`INSSN-CHA-2024-0273`, doc_id 198948 et 199175) : seule la version la plus récente est indexée.

## Limites connues

- Des identifiants se répètent dans une même lettre (ex. deux `III.1`) : la citation peut être ambiguë, le `chunk_id` reste unique.
- 14 chunks dépassent 4 000 caractères (paragraphes uniques très longs dans le PDF), maximum 7 137.
- La date de la liste du site peut différer de la date écrite dans la lettre (ex. 15 contre 16 septembre) : la date de la liste est conservée.
