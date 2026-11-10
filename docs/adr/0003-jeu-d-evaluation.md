# ADR-0003 : jeu d'évaluation (50 questions) et règles de mesure

- **Statut** : accepté.
- **Contexte** : mesurer le pipeline (découpage par demande, recherche hybride, reranker, CRAG) avec des chiffres reproductibles, à partir de questions ancrées dans le texte exact des lettres.

## Décisions

1. **Construction** : 60 brouillons écrits depuis le texte exact des chunks indexés, challengés, puis réduits à **50** (25 recherches d'un point, 15 comparaisons, 10 sans réponse). Fichier : `data/eval/questions.yaml`.
2. **Contrôles du challenge** (exécutés avant validation) :
   - chaque réponse de référence cite ses (lettre, demande) attendues, et chaque référence existe dans l'index (test `pytest`) ;
   - chaque nombre, sigle et nom propre d'une réponse de référence figure dans le texte source ; les quatre passages rédigés par déduction ont été corrigés (`C01`, `C02`, `C04`, `C12`) ;
   - ambiguïté des questions, testée avec un BM25 de référence indépendant du RAG : le chunk attendu est en rang 1 pour 23 des 25 recherches, en rang 2 pour `L01` (même lettre, demande voisine), en rang 9 pour `L29` (référence explicite, traitée par filtre) ;
   - questions sans réponse : 8 portent sur un sujet absent, vérifié à 0 occurrence dans le corpus (Orano et La Hague, sanctions et mises en demeure, Alstom, radon, légionelles, lettre de 2019, demande II.12 inexistante, date de mise en service d'un réacteur de Paluel) ; 1 est hors sujet ; 1 (`N11`, cybersécurité) a une seule occurrence descriptive, sans demande.
3. **10 questions retirées** :
   - `N03` : le corpus contient des demandes sur la poursuite du fonctionnement au-delà de la 4e visite décennale (`INSSN-DCN-2024-0301`, `INSSN-DCN-2024-0297`) ; l'absence n'est donc pas établie ;
   - `C18` : deux demandes d'une même lettre, hors périmètre d'une comparaison ;
   - `C07` et `C14` : thème plus large que la preuve attendue (3 demandes sur 15 pour `C07`, 2 sur 8 pour `C14`) ;
   - `L05`, `L08`, `L09`, `L11`, `L21` : même demande attendue qu'une comparaison conservée ; `N06` : sujet absent déjà couvert par `N05` et `N07`.
4. **`expected` = preuve minimale, notée par rappel** : le rappel des citations (part des (lettre, demande) attendus cités) est l'indicateur principal. La précision des citations (part des citations présentes dans la liste attendue) mesure la concision des réponses. Chaque citation est rendue par le code depuis les métadonnées de l'index, donc toujours un couple (lettre, demande) existant.
5. **Split** : 30 dev (réglages, seuil du reranker, prompts) et 20 test (gelé, chiffres du README), stratifié par type (dev 15 / 9 / 6, test 10 / 6 / 4), reproductible par hachage (`assign_splits`, seed 2026, vérifié par test). Les questions qui partagent une demande attendue sont dans le même split (4 groupes) pour éviter la fuite.
6. **Validation** : réponses de référence relues contre le texte source, puis acceptées par l'auteur du dépôt.
7. **Intervalles de confiance calculés** (bootstrap, 95 %) et conservés dans les runs ; la page et le README n'affichent que les valeurs. Résultats dans l'ADR-0004.
8. **Chunks multi-demandes** : 21 chunks portent une seconde étiquette de demande (ex. `III.1` et `III.2` pour `L27`) ; la notation par rappel et les étiquettes lues dans le texte des chunks les couvrent.
