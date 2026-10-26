# ADR-0003 : jeu d'évaluation (50 questions) et règles de mesure

- **Statut** : accepté.
- **Contexte** : mesurer le pipeline (découpage par demande, recherche hybride, reranker, CRAG) avec des chiffres reproductibles. Aucun expert métier ASNR/EDF n'est disponible pour fournir les questions.

## Décisions

1. **Construction** : 60 brouillons écrits depuis le texte exact des chunks indexés, challengés, puis réduits à **50** (25 recherches d'un point, 15 comparaisons, 10 sans réponse). Fichier : `data/eval/questions.yaml`.
2. **Contrôles du challenge** (exécutés avant validation) :
   - chaque réponse de référence cite ses (lettre, demande) attendues, et chaque référence existe dans l'index (test `pytest`) ;
   - chaque nombre, sigle et nom propre d'une réponse de référence figure dans le texte source ; les quatre passages rédigés par déduction ont été corrigés (`C01`, `C02`, `C04`, `C12`) ;
   - ambiguïté des questions, testée avec un BM25 local indépendant du système : le chunk attendu est en rang 1 pour 23 des 25 recherches, en rang 2 pour `L01` (même lettre, demande voisine), en rang 9 pour `L29` (référence explicite, traitée par filtre) ;
   - questions sans réponse : 8 portent sur un sujet absent, vérifié à 0 occurrence dans le corpus (Orano et La Hague, sanctions et mises en demeure, Alstom, radon, légionelles, lettre de 2019, demande II.12 inexistante, date de mise en service d'un réacteur de Paluel) ; 1 est hors sujet ; 1 (`N11`, cybersécurité) a une seule occurrence descriptive, sans demande.
3. **10 questions retirées** :
   - `N03` : la prolongation du fonctionnement au-delà de 60 ans n'est pas démontrée absente, le corpus contient des demandes sur la poursuite du fonctionnement au-delà de la 4e visite décennale (`INSSN-DCN-2024-0301`, `INSSN-DCN-2024-0297`) ;
   - `C18` : deux demandes d'une même lettre, pas une comparaison ;
   - `C07` et `C14` : thème trop large pour la preuve attendue (3 demandes sur 15 pour `C07`, 2 sur 8 pour `C14`) ;
   - `L05`, `L08`, `L09`, `L11`, `L21` : même demande attendue qu'une comparaison conservée ; `N06` : sujet absent déjà couvert par `N05` et `N07`.
4. **`expected` = preuve minimale, notée par rappel** : citer une demande pertinente absente de la liste n'est pas une erreur. La précision des citations se mesure sur l'existence de la citation parmi les extraits fournis au générateur, pas sur la liste `expected`.
5. **Split** : 30 dev (réglages, seuil du reranker, prompts) et 20 test (gelé, chiffres du README), stratifié par type (dev 15 / 9 / 6, test 10 / 6 / 4), reproductible par hachage (`assign_splits`, seed 2026, vérifié par test). Les questions qui partagent une demande attendue sont dans le même split (4 groupes) pour éviter la fuite.
6. **Le pipeline n'a pas été exécuté sur ces 50 questions.** Seules six questions ad hoc, hors jeu, ont servi aux premiers essais (ADR-0002).

## Limites

- Aucune relecture par un expert métier : la validation repose sur la comparaison avec le texte source et sur l'acceptation de l'auteur du dépôt. À mentionner dans le README.
- 50 questions : les écarts de quelques points ne sont pas significatifs ; publier des intervalles de confiance (bootstrap) avec les chiffres.
- Les réponses de référence reformulent les lettres : ce n'est pas une interprétation réglementaire.
- 21 chunks contiennent encore une seconde étiquette de demande (ex. `III.1` et `III.2` pour `L27`) ; effet à mesurer dans l'évaluation.
