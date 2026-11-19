# ADR-0001 : extraction PDF et découpage par demande

- **Statut** : accepté
- **Contexte** : 125 lettres de suite (Services centraux d'EDF, 2023-2026), 780 pages, texte natif, aucun scan.

## Décisions

1. **Extraction avec PyMuPDF (blocs).** Texte natif, une colonne, peu de tableaux : un script PyMuPDF dédié à la préparation du corpus est gratuit et reproductible. En-têtes et pieds de page retirés par motifs.
2. **Un chunk par demande ou observation**, précédé du constat qui la motive (contexte plafonné à 2 500 caractères ; le texte plus ancien reste indexé comme chunk de section). Un bloc PDF qui contient plusieurs demandes (« … définies. Demande II.2 Tirer … ») est coupé à chaque nouvelle étiquette : chaque citation `II.1` couvre ainsi exactement la demande `II.1` (86 chunks sur 765 regroupaient auparavant plusieurs demandes). 21 chunks conservent une seconde étiquette, reprise textuelle dans le contexte. Métadonnées : `letter_ref`, `inspection_date`, `site`, `title`, `section`, `item_id`, `item_type`, `page`.
3. **Le numéro de lettre est lu dans le corps du PDF**, source fiable face aux noms de fichier du site (1 référence correspond à 2 PDF distincts, un fichier est nommé « Lettre de suite publiée », un autre contient une référence avec un espace). Les PDF sont nommés par `doc_id` (identifiant de téléchargement du site).
4. **Baseline** `chunking_mode: fixed` (1 000 caractères, recouvrement 150) pour mesurer le gain du découpage par demande ; bascule par `config/settings.yaml`.

## Constats sur le corpus (tests sur les 125 lettres)

- 1 296 chunks après dédoublonnage : 625 demandes, 240 observations, 35 constats, 233 synthèses, 163 sections libres.
- Formats d'étiquettes rencontrés : `Demande II.1`, `Demande n°A-1`, `Demande d'action complémentaire II.3`, `Demande de compléments N°II.2`, `Constat n° III.1` (sans deux-points), `II.5. Je vous demande…`, `Demande n°1`.
- 2 lettres de structure libre : repli par taille (`section: unstructured`).
- Numéro de lettre : référence d'inspection du texte si elle est valide (préfixe INSSN, INSNP ou CODEP, pas de numéro 0000) ; faute connue `INSNN` corrigée en `INSSN` ; à défaut la « Référence courrier » du texte ; en dernier recours le nom de fichier.
- Une lettre republiée sous la même référence (`INSSN-CHA-2024-0273`, doc_id 198948 et 199175) : seule la version la plus récente est indexée.

## Particularités gérées

- Un identifiant répété dans une même lettre (15 couples lettre/identifiant, ex. deux `III.1`, souvent un constat scindé en deux blocs) garde une citation exacte ; le `chunk_id` reste unique.
- 6 chunks dépassent 4 000 caractères (paragraphes uniques très longs dans le PDF), maximum 5 394 : le contexte du modèle les accepte intégralement.
- La date retenue est celle de la liste du site (source unique et homogène).
