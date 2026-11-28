# ADR-0002 : recherche hybride avec reranking et boucle CRAG

- **Statut** : accepté. Mesures : ADR-0004.
- **Contexte** : index `asnr-letters-request` (1 296 chunks, vecteurs 1 024 dimensions, AI Search Gratuit). Objectif : citation exacte (n° de lettre + n° de demande) et refus sans preuve.

## Décisions

1. **Recherche** : mots-clés (analyseur français) + vecteurs fusionnés par AI Search, puis reranker sémantique ; la question est vectorisée par le code (`text-embedding-3-small`).
2. **Référence exacte dans la question** (« demande II.1 de la lettre INSSN-DCN-2025-0351 ») : regex, puis filtre OData (`letter_ref`, `item_id`). Sondage initial : la bonne lettre est retrouvée 4 fois sur 4 par les mots-clés, 0 sur 4 par les vecteurs, 1 sur 4 par la fusion simple.
3. **Plafond de 4 chunks par lettre sur 8**, pour que les comparaisons reçoivent plusieurs lettres.
4. **CRAG** : `gpt-6-luna` évalue les extraits en un appel ; aucun extrait pertinent : une reformulation, une nouvelle recherche, puis refus. Reranker sous 2,0 sur 4 (minimum des questions avec réponse au dev : 2,17) : refus sans appel LLM. Référence exacte trouvée : preuve directe, sans évaluation. Évaluateur en échec : les extraits passent et le générateur refuse seul sans preuve.
5. **Citations rendues par le code** : le modèle cite des numéros d'extrait, le code écrit `[lettre, demande]` depuis les métadonnées de l'index ; une référence inventée est impossible, un numéro inexistant est écarté et compté.
6. **Robustesse** : `reasoning_effort: low`, délai de 45 s et 2 reprises sur les appels LLM, authentification préchauffée (`warm_up()`).
7. **Traçage OpenTelemetry** : `rag.question` > `rag.retrieve`, `rag.grade`, `rag.rewrite`, `rag.generate`.

## Scores du reranker (dev)

Questions avec réponse 2,17 à 3,0 ; sujets plausibles absents 1,92 à 2,53 ; hors sujet 1,3 à 1,5. L'évaluateur LLM départage les sujets plausibles absents.
