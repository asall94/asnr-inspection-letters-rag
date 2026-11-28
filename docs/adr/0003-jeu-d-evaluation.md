# ADR-0003 : jeu d'évaluation (50 questions) et règles de mesure

- **Statut** : accepté.
- **Contexte** : chiffres reproductibles à partir de questions ancrées dans le texte exact des lettres.

## Décisions

1. **50 questions** (25 recherches d'un point, 15 comparaisons, 10 sans réponse), `data/eval/questions.yaml`, retenues parmi 60 brouillons challengés.
2. **Contrôles** : chaque réponse de référence cite ses (lettre, demande) attendues, toutes présentes dans l'index (test `pytest`) ; chaque nombre, sigle et nom propre figure dans le texte source ; ambiguïté mesurée avec un BM25 indépendant du RAG (chunk attendu en rang 1 pour 23 recherches sur 25) ; 8 questions sans réponse portent sur un sujet à 0 occurrence dans le corpus.
3. **Notation par rappel** : le rappel des citations (part des couples (lettre, demande) attendus cités) est l'indicateur principal ; la précision mesure la concision. Les citations étant rendues par le code, tout couple cité existe.
   Hit@k, MRR et rappel de recherche portent sur les `top_k` premiers passages, après fusion des sous-recherches ; Hit@8 mesure au moins une preuve attendue. Les questions répondables constituent l'effectif ; les questions sans réponse sont mesurées par les refus justifiés.
4. **Split** : 30 dev (réglages) et 20 test gelé (chiffres du README), stratifiés par type (15 / 9 / 6 et 10 / 6 / 4), reproductibles par hachage (`assign_splits`, seed 2026, testé) ; les questions qui partagent une demande attendue restent dans le même split.
5. **Intervalles de confiance** (bootstrap 95 %) conservés dans les runs ; la page et le README affichent les valeurs. Résultats : ADR-0004.
6. **Validation** : réponses de référence relues contre le texte source, puis acceptées par l'auteur du dépôt.
