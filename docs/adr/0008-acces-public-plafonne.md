# ADR-0008 : accès public sans invitation, plafonné

- **Statut** : accepté.
- **Contexte** : une URL partageable doit permettre d'essayer la solution sans compte. Les points d'accès Foundry exigent une identité Entra et le reranker du niveau Gratuit d'AI Search plafonne à 1 000 requêtes par mois pour tous. L'accès par invitation Entra reste disponible (décision 11).

## Décisions

1. **Façade** : page statique (Blob) → Azure Function Flex Consumption (France Central, Python 3.12) → agent hébergé Foundry. La fonction a sa propre identité managée : `Foundry User` sur le projet, `Search Index Data Reader` sur la recherche, rôles de données sur son propre compte de stockage ; aucune clé (le compte refuse les clés partagées).
2. **Plafonds** (`src/asnr_rag/public_demo.py`) : quota de questions par visiteur et par jour, longueur maximale d'une question, interrupteur d'arrêt, déclarés dans `.env` (modèle `.env.example` : `PUBLIC_MAX_QUESTIONS_PER_USER`, `PUBLIC_MAX_QUESTION_CHARS`, `PUBLIC_DEMO_ENABLED`) et appliqués par `python scripts/deploy_public_api.py --settings-only`. Un nombre est le plafond ; variable absente, vide ou invalide : aucun plafond ; un plafond retiré du `.env` est aussi retiré de la fonction.
3. **Dimensionnement** : 1,45 requête de reranker par question en moyenne (43 pour 30 questions au dev, 29 pour 20 au test) ; le quota mensuel (1 000 requêtes) est partagé avec les évaluations et devient la seule limite sans plafond par visiteur. Quand une requête échoue, la façade répond « indisponible » et la page affiche ses exemples enregistrés.
4. **Compteurs** : une entité Azure Table par visiteur et par jour, mise à jour avec ETag (atomique sans verrou, testé avec 25 questions concurrentes). Le visiteur est un HMAC-SHA256 de son adresse avec un sel d'application et la date ; ni adresse ni question stockées.
5. **Écran d'injection** : le détecteur de l'agent (ADR-0006) répond avant tout compteur, recherche ou appel de modèle, en moins de 0,5 s (7,3 s via l'agent).
6. **Exemples enregistrés** : 4 réponses (recherche, comparaison, traçabilité, sécurité) générées par `scripts/build_demo_examples.py` depuis l'agent déployé avec leurs passages (`site/examples.json`) ; elles prennent le relais en cas de plafond, de quota ou de panne.
7. **Sources consultables** : chaque `[lettre, demande]` ouvre le passage cité (3 au plus, 6 000 caractères, jamais la lettre entière), la demande surlignée par règle fixe (sans LLM) et le lien vers la lettre sur asnr.fr. `/api/source` interroge l'index par filtre (sans reranker, donc sans quota), motifs stricts, cache de 256 entrées, 100 consultations par visiteur et par jour. Un passage non numéroté se cite avec son numéro de bloc.
8. **Page** : conversation, vocabulaire métier, 4 exemples, glossaire (ADR-0010), « Copier la réponse », fenêtre « Évaluation du RAG » (6 résultats clés et tableau détaillé ; `site/evaluation.json` produit par `scripts/build_evaluation_panel.py` et comparé aux runs par un test) et fenêtre « À propos » (documents publics de l'ASNR, solution indépendante, réponses non réglementaires). Content-Security-Policy avec empreinte SHA-256 du script, `connect-src` limité à l'API, rendu par nœuds DOM (aucun `innerHTML`).
9. **CORS** : seule l'adresse de la page est autorisée ; le déploiement remplace les origines obsolètes et le test de fumée exige l'en-tête `Access-Control-Allow-Origin`.
10. **Avis** : `POST /api/feedback` enregistre le dernier choix (pouce haut ou bas) par réponse, sous un identifiant aléatoire ; ni question, ni réponse, ni adresse écrites ; 20 envois par visiteur et par jour ; `scripts/read_feedback.py` agrège.
11. **Invitation** : `scripts/invite_user_by_mail.py <e-mail>` crée l'invité Entra (B2B) ; Microsoft ajoute le lien vers le Playground, puis le script attribue `Foundry User` sur le projet. Sans compte Microsoft, un code à usage unique est envoyé, Gmail compris.

## Vérifications

- Tests : plafonds, jour suivant, libération en cas d'échec de l'agent, injection sans quota, requêtes invalides, concurrence ETag, rendu de la page et en-tête CSP, glossaire, encart de qualité.
- Essais réels sur Azure : question réelle en 12 s (comparaison 22 s) ; deuxième question refusée en 3 s avec un plafond de 1 ; interrupteur coupé puis rétabli ; en-tête CORS de l'origine de la page ; rôles de la fonction limités à son stockage, au projet et à la recherche.
- Page servie dans Edge, contre l'API réelle et une API simulée : envoi au clavier, pastilles de sources, exemples sans appel, aucune erreur de console ni de CSP.

## Coût

LLM : 0,0005 à 0,001 $ par question ; le reste (Functions, stockage, Application Insights) de l'ordre de quelques centimes par mois.
