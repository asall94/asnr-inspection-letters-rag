# ADR-0007 : décomposition des questions de comparaison

- **Statut** : accepté.
- **Contexte** : sur les comparaisons du dev (9 questions), la recherche retrouve les preuves attendues (rappel 90 %, Hit@8 100 %) ; la correction du juge plafonne à 65 % : 6 questions sur 9 ont toutes leurs preuves dans le top 8, la réponse restitue trop peu de détails par lettre ou fournisseur, et 3 questions ont une preuve manquante (C06, C09, C13).

## Décision

1. **Déclencheur lexical** (`src/asnr_rag/decompose.py`) : vocabulaire de comparaison (compar*, différen*, similitude*, rapproch*, versus, par rapport à, respectivement, …) ou au moins deux références de lettre dans la question. Les 35 questions hors comparaison du jeu d'évaluation ne déclenchent rien : lookups et refus gardent exactement leur chemin et leur latence.
2. **Un appel LLM** (`gpt-6-luna`, effort `low`) découpe la question en 2 à 4 sous-questions autonomes, une par lettre, fournisseur ou période. Un verdict à moins de deux parties renvoie vers le chemin standard.
3. **Une recherche par sous-question**, en parallèle (4 chunks chacune, contexte de tracing conservé), fusionnées par intercalage de rang ; un chunk trouvé pour deux parties reste avec la première.
4. **Une seule évaluation CRAG** du contexte fusionné (seuil du reranker sur le meilleur score des parties).
5. **Génération groupée** : extraits regroupés sous leur sous-question, consigne de restituer toutes les exigences de chaque partie (objet, action, délai, nom) puis de dégager points communs et différences ; une partie sans extrait pertinent est signalée comme telle.
6. Réglages dans `config/settings.yaml` : `decompose_enabled`, `decompose_instruction`, `max_parts`, `chunks_per_part`. Variantes d'évaluation : `crag` (V1), `crag_decomp_plain` (recherche seule), `crag_decomp`.

## Mesures

Comparaisons, avant (V1) → après (V2), juge `gpt-6-sol`, intervalles bootstrap 95 % :

| | Dev (9) | Test gelé (6) | Dev + test (15) |
|---|---|---|---|
| Correction | 65 % [56-73] → **81 %** [66-94] | 39 % [20-60] → **76 %** [53-94] | 55 % → **79 %** |
| Rappel des citations | 84 % [71-96] → 82 % [69-94] | 55 % [25-85] → **79 %** [58-97] | 72 % → **81 %** |
| Faux refus | 0 % → 0 % | 17 % → **0 %** | |
| Fidélité | 92 % → 93 % | 96 % → 95 % | |
| p50 | 4,6 s → 11,2 s | 4,4 s → 12,6 s | |
| $/question | 0,00063 → 0,00088 | 0,00072 → 0,00105 | |

Pipeline complet (30 + 20 questions) : correction dev 81 % → **88 %**, test 71 % → **84 %** ; rappel des citations test 83 % → **92 %** ; faux refus test 6 % → **0 %** ; fidélité 94-95 % ; refus justifiés inchangés (dev 5/6, test 4/4) ; lookups : citation exacte 100 %, latence p50 3,1 s. Mesure du 31/10/2026 sur le prompt déployé (ADR-0009) : correction dev 86 %, test 82 % ; rappel des citations dev 94 %, test 88 % ; fidélité dev 89 %, test 95 % ; faux refus 0 % ; refus justifiés dev 5/6, test 4/4.

**Attribution** (dev, 9 comparaisons, trois variantes comparées sur les mêmes questions) :

| Variante | Rappel citations | Correction | Fidélité | Faux refus |
|---|---|---|---|---|
| V1, une recherche | 70 % | 63 % | 96 % | 11 % |
| recherche par partie seule | **92 %** | 70 % | 85 % | 0 % |
| recherche par partie + restitution détaillée | 82 % | **76 %** | **94 %** | 0 % |

La recherche par partie apporte les citations et supprime le faux refus ; la consigne de restitution apporte la correction et ramène la fidélité à 94 %. Deux exécutions de la V1 sur ces 9 questions donnent 65 % et 63 % de correction, deux exécutions de la V2 donnent 76 % et 81 % : l'écart est stable d'un run à l'autre.

Les splits dev et test sont mesurés pour chaque version figée (V1, puis V2) ; aucun réglage n'a été fait sur le test. Résultats détaillés par question (sous-questions, contexte, verdicts du juge) dans `data/eval/runs/{dev,test}-crag_decomp.json` et `dev-comparison-*.json`.

## Compromis retenu

Les comparaisons coûtent environ +40 % et +7 s de latence médiane (appel de découpage, plusieurs recherches en parallèle, réponse détaillée de 2 000 à 3 300 caractères) pour +24 points de correction sur 15 questions. Le reste du trafic ne change pas.
