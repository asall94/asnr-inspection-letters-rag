# ADR-0002 : recherche hybride avec reranking et boucle CRAG

- **Statut** : accepté, à confirmer par l'évaluation (50 questions). Les chiffres ci-dessous viennent d'un sondage de 5 à 6 questions.
- **Contexte** : index `asnr-letters-request` (1 165 chunks, vecteurs 1 024 dimensions, niveau AI Search Gratuit). Objectif : citations exactes (n° de lettre + n° de demande) et refus sans preuve.

## Décisions

1. **Recherche** : mots-clés (analyseur français) + vecteurs, fusionnés par AI Search, puis reranker sémantique. La question est vectorisée par notre code (`text-embedding-3-small`), pas par l'index (pas de vectoriseur).
2. **Références exactes dans la question** (« demande II.1 de la lettre INSSN-DCN-2025-0351 ») : extraites par regex et appliquées comme **filtre OData** (`search.in(letter_ref, …)`, plus `item_id` quand la lettre et la demande sont uniques). Raison : sur une référence exacte, les mots-clés seuls retrouvent la bonne lettre en 4 résultats sur 4, les vecteurs seuls en 0 sur 4, et la fusion simple n'en garde qu'1 sur 4.
3. **Un plafond de chunks par lettre** (4 sur 8) pour que les questions de comparaison reçoivent plusieurs lettres.
4. **CRAG** :
   - Recherche, puis évaluation des extraits par `gpt-6-luna` (un seul appel pour tous les extraits).
   - Aucun extrait pertinent : **une seule reformulation**, une nouvelle recherche et une nouvelle évaluation, puis refus.
   - **Score du reranker sous un seuil** (1,5 sur 4, provisoire) : refus immédiat, sans appel LLM ni reformulation. Mesuré : la reformulation fait monter le score d'une question hors sujet (1,5 à 2,6), donc le seuil ne vaut que sur la question d'origine.
   - **Référence exacte trouvée** (lettre + demande) : pas d'évaluation LLM. L'évaluateur a rejeté une fois un extrait évidemment correct (non déterministe : `temperature` n'est pas réglable sur `gpt-6-luna`).
   - Évaluateur en échec (JSON invalide deux fois) : on laisse passer, et le générateur refuse seul s'il n'a pas de preuve.
5. **Citations rendues par le système** : le modèle cite des numéros d'extrait (`[1]`), le code les remplace par `[lettre, demande]` lues dans les métadonnées de l'index. Constat avant ce changement : le modèle avait cité `II.2` pour un extrait `II.1`. Désormais une référence ne peut plus être inventée ; un numéro d'extrait inexistant est écarté et compté.
6. **Latence** : `reasoning_effort: low` (réglable par rôle). L'authentification Entra à froid coûte environ 15 s une seule fois par processus : `RagPipeline.warm_up()` la sort des mesures.

## Mesures du sondage (une question, en processus chaud)

| Question | Parcours | Durée | Tokens (in/out) |
|---|---|---|---|
| Thème, réponse présente | recherche, évaluation, génération | 5,2 s | 9 486 / 489 |
| Lettre + demande exactes | recherche, génération | 2,5 s | 527 / 117 |
| Comparaison de deux lettres citées | recherche, évaluation, génération | 3,7 s | 6 840 / 281 |
| Sujet plausible mais absent du corpus | recherche, évaluation, reformulation, recherche, évaluation, refus | 5,5 s | 4 895 / 293 |
| Hors sujet | recherche, refus sur seuil | 0,5 s | 22 / 0 |

Scores du reranker observés : questions avec réponse 2,26 à 2,96 ; sujet plausible absent 1,95 à 2,00 ; hors sujet 1,27 à 1,50. Le seuil seul ne sépare pas le deuxième cas des bonnes réponses : l'évaluateur LLM est nécessaire.

## Limites connues

- Seuil 1,5 provisoire : à calibrer sur les 30 questions de développement (minimum observé sur les questions avec réponse : 2,26).
- Le quota gratuit du reranker sémantique du niveau Gratuit (à vérifier sur la page de tarification) est consommé à raison de 1 à 2 recherches par question.
- L'agent du portail Foundry reste en mots-clés simples (`query_type: simple`) tant que l'index n'a pas de vectoriseur.
