# ADR-0007 : décomposition des questions de comparaison

- **Statut** : accepté.
- **Contexte** : sur les 9 comparaisons du dev, la recherche retrouve les preuves (rappel 90 %, Hit@8 100 %) mais la correction plafonne à 65 % : la réponse restitue trop peu de détails par lettre ou fournisseur, et 3 questions ont une preuve manquante.

## Décision

1. **Déclencheur lexical** (`src/asnr_rag/decompose.py`) : vocabulaire de comparaison ou au moins deux références de lettre. Les 35 questions hors comparaison du jeu ne déclenchent rien ; lookups et refus gardent leur chemin et leur latence.
2. **Un appel LLM** (`gpt-6-luna`, effort `low`) découpe la question en 2 à 4 sous-questions autonomes (une par lettre, fournisseur ou période) ; moins de deux parties : chemin standard.
3. **Une recherche par sous-question**, en parallèle (4 chunks chacune), fusionnées par intercalage de rang.
4. **Une évaluation CRAG** du contexte fusionné, puis **génération groupée** : extraits regroupés par sous-question, restitution de toutes les exigences de chaque partie (objet, action, délai, nom), points communs et différences ; une partie sans extrait pertinent est signalée.
5. Réglages `config/settings.yaml` : `decompose_enabled`, `decompose_instruction`, `max_parts`, `chunks_per_part` ; variantes d'évaluation `crag`, `crag_decomp_plain`, `crag_decomp`.

## Mesures

Comparaisons, avant (V1) → après (V2), juge `gpt-6-sol` :

| | Dev (9) | Test gelé (6) | Dev + test (15) |
|---|---|---|---|
| Correction | 65 % → **81 %** | 39 % → **76 %** | 55 % → **79 %** |
| Rappel des citations | 84 % → 82 % | 55 % → **79 %** | 72 % → **81 %** |
| Faux refus | 0 % → 0 % | 17 % → **0 %** | |
| p50 | 4,6 s → 11,2 s | 4,4 s → 12,6 s | |
| $/question | 0,00063 → 0,00088 | 0,00072 → 0,00105 | |

- **Attribution** (dev) : la recherche par partie apporte les citations (rappel 70 % → 92 %) et supprime le faux refus ; la consigne de restitution apporte la correction (70 % → 76 %) et ramène la fidélité de 85 % à 94 %.
- Pipeline complet : correction dev 81 % → 88 %, test 71 % → 84 % ; rappel des citations test 83 % → 92 % ; faux refus test 6 % → 0 %. Mesure finale du 31/10/2026 sur le prompt déployé (ADR-0009) : README.
- Aucun réglage sur le test gelé ; détails par question dans `data/eval/runs/{dev,test}-crag_decomp.json`.

## Compromis retenu

Les comparaisons coûtent environ +40 % et +7 s de latence médiane pour +24 points de correction sur 15 questions ; le reste du trafic est inchangé.
