# ADR-0002 : recherche hybride avec reranking et boucle CRAG

- **Statut** : accepté. Mesures sur les 30 questions dev : ADR-0004.
- **Contexte** : index `asnr-letters-request` (1 296 chunks, vecteurs 1 024 dimensions, niveau AI Search Gratuit). Objectif : citations exactes (n° de lettre + n° de demande) et refus sans preuve.

## Décisions

1. **Recherche** : mots-clés (analyseur français) + vecteurs, fusionnés par AI Search, puis reranker sémantique. La question est vectorisée par notre code (`text-embedding-3-small`), l'index stocke les vecteurs.
2. **Références exactes dans la question** (« demande II.1 de la lettre INSSN-DCN-2025-0351 ») : extraites par regex et appliquées comme **filtre OData** (`search.in(letter_ref, …)`, plus `item_id` quand la lettre et la demande sont uniques). Mesure du sondage initial : sur une référence exacte, les mots-clés seuls retrouvent la bonne lettre en 4 résultats sur 4, les vecteurs seuls en 0 sur 4, la fusion simple en 1 sur 4 ; le filtre garantit la bonne lettre.
3. **Un plafond de chunks par lettre** (4 sur 8) pour que les questions de comparaison reçoivent plusieurs lettres.
4. **CRAG** :
   - Recherche, puis évaluation des extraits par `gpt-6-luna` (un seul appel pour tous les extraits). Pour une comparaison, un extrait est pertinent dès qu'il concerne l'un des fournisseurs ou l'une des lettres comparés, sur le thème demandé.
   - Aucun extrait pertinent : **une seule reformulation**, une nouvelle recherche et une nouvelle évaluation, puis refus.
   - **Score du reranker sous 2,0 sur 4** (calibré sur le dev : minimum des questions avec réponse 2,17) : refus immédiat, sans appel LLM ni reformulation. Le seuil s'applique à la question d'origine, la reformulation faisant monter le score d'un sujet hors périmètre (1,5 à 2,6).
   - **Référence exacte trouvée** (lettre + demande) : preuve directe, pas d'évaluation LLM.
   - Évaluateur en échec (JSON invalide deux fois) : les extraits passent, et le générateur refuse seul s'il n'a pas de preuve.
   - Le générateur répond « Je n'ai pas trouvé d'élément dans les lettres. » (`refus: true`) quand les extraits sont étrangers au sujet demandé.
5. **Citations rendues par le système** : le modèle cite des numéros d'extrait (`[1]`), le code les remplace par `[lettre, demande]` lues dans les métadonnées de l'index. Une référence ne peut donc pas être inventée ; un numéro d'extrait inexistant est écarté et compté.
6. **Latence et robustesse** : `reasoning_effort: low` (réglable par rôle) ; client LLM avec délai de 45 s et 2 reprises ; `RagPipeline.warm_up()` charge l'authentification Entra avant les mesures et au démarrage de l'agent hébergé.
7. **Traçage** : spans OpenTelemetry `rag.question` > `rag.retrieve` / `rag.grade` / `rag.rewrite` / `rag.generate`.

## Parcours observés

| Cas | Parcours |
|---|---|
| Lettre + demande exactes | recherche filtrée, génération |
| Comparaison de deux lettres citées | recherche, évaluation, génération |
| Sujet plausible absent du corpus | recherche, évaluation, reformulation, recherche, évaluation, refus |
| Hors sujet | recherche, refus sur seuil (aucun appel LLM) |

Scores du reranker (dev) : questions avec réponse 2,17 à 3,0 ; sujets plausibles absents 1,92 à 2,53 ; hors sujet 1,3 à 1,5. L'évaluateur LLM départage les sujets plausibles absents.

## Évolution

L'agent du portail Foundry de test utilise les mots-clés simples (`query_type: simple`) ; un vectoriseur dans l'index lui donnerait la recherche hybride. L'agent hébergé exécute le pipeline complet.
