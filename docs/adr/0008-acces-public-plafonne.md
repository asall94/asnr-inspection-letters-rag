# ADR-0008 : accès public sans invitation, plafonné

- **Statut** : accepté.
- **Contexte** : une URL partageable (CV) doit permettre d'essayer l'assistant sans compte. Les points d'accès Foundry exigent une identité Entra (pas d'accès anonyme) et le reranker sémantique du niveau Gratuit d'AI Search plafonne à 1 000 requêtes par mois pour tous les utilisateurs. L'accès par invitation Entra reste disponible.

## Décisions

1. **Façade publique** : page statique (Blob) → Azure Function Flex Consumption (France Central, Python 3.12) → agent hébergé Foundry. La fonction a sa propre identité managée : `Foundry User` sur le projet, et rôles de données sur **son propre compte de stockage** uniquement (compteurs, fichiers de l'hôte, paquet de déploiement), distinct du compte qui sert la page. Aucune clé : le compte refuse les clés partagées, le stockage de l'hôte passe par l'identité.
2. **Plafonds** (`src/asnr_rag/public_demo.py`) : 3 questions par visiteur et par jour, 15 par jour au total, 400 caractères par question, interrupteur d'arrêt. Valeurs réglables dans `.env` (`PUBLIC_MAX_QUESTIONS_PER_USER`, `PUBLIC_MAX_QUESTIONS_PER_DAY`, `PUBLIC_MAX_QUESTION_CHARS`, `PUBLIC_DEMO_ENABLED`), appliquées par `python scripts/deploy_public_api.py --settings-only` (environ une minute).
3. **Dimensionnement** : une question consomme en moyenne 1,45 requête de reranker (43 requêtes pour 30 questions au dev, 29 pour 20 au test). 15 questions par jour représentent environ 650 requêtes par mois et laissent environ 350 requêtes aux évaluations.
4. **Compteurs** : une entité Azure Table par jour, mise à jour avec ETag (atomique sans verrou, vérifié en tests par 25 questions concurrentes). Le visiteur est une empreinte HMAC-SHA256 de son adresse avec un sel d'application et la date du jour : aucune adresse ni question n'est stockée, l'empreinte ne relie pas deux jours. Plafond par visiteur et plafond global ensemble : le plafond global protège le budget et le quota même si l'adresse est falsifiée.
5. **Écran d'injection dans la façade** : le même détecteur que l'agent (ADR-0006) répond avant tout compteur, recherche ou appel de modèle. Un refus passant par l'agent prend environ 7 s (mesure : 7,3 s), l'écran répond en moins de 0,5 s sans consommer de quota.
6. **Mode vitrine** : 8 réponses enregistrées (7 questions du dev : 3 recherches, 2 comparaisons, 2 refus ; une tentative d'injection), `site/examples.json`, générées par `scripts/build_demo_examples.py` depuis l'agent déployé (version 6). La vitrine reste affichée en permanence ; elle prend le relais quand un plafond, le quota ou une panne ferme le direct, sans coût ni dépendance.
7. **Page** : interface de conversation (bulles, indicateur de saisie, Entrée envoie et Maj+Entrée saute une ligne, mise en page mobile et thème sombre), en-tête minimal, 4 exemples cliquables (un par type) et 4 de plus sur demande, affichés comme une vraie conversation sans appel en direct. Les références `[lettre, demande]` des réponses deviennent des pastilles (« INSSN-DEP-2025-0363 · II.2 ») avec la mention « Sources : n° de lettre · n° de demande ». Content-Security-Policy avec empreinte SHA-256 du script (aucun `unsafe-inline` pour les scripts), `connect-src` limité à l'adresse de l'API, rendu des réponses par nœuds DOM (aucun `innerHTML`), valeurs injectées à la publication (`FOUNDRY_PLAYGROUND_URL`, adresse de l'API, exemples) et validées (hôtes `ai.azure.com` et `*.azurewebsites.net`).
8. **Mentions** : documents publics de l'ASNR avec lien vers ses mentions légales, démonstration indépendante non affiliée, réponses non réglementaires.

## Vérifications

- 172 tests au total, dont ceux de la façade : plafonds, jour suivant, libération en cas d'échec de l'agent, injection sans quota, requêtes invalides, concurrence ETag, régression de verrou, rendu de la page et en-tête CSP.
- Essais réels sur Azure : question réelle en 12 s (comparaison : 22 s), plafond par visiteur réglé à 1 (deuxième question refusée en 3 s avec le message prévu), interrupteur coupé puis rétabli, en-tête CORS de l'origine de la page, rôles de l'identité de la fonction limités à son stockage et au projet.
- Exécution de la page servie dans Edge (piloté par puppeteer-core depuis un dossier temporaire, hors dépôt), contre l'API réelle et contre une API simulée : Entrée envoie, Maj+Entrée saute une ligne, pastilles de sources et gras corrects, exemples affichés sans appel, aucune erreur de console ni de CSP.

## Coût

LLM : 0,0005 à 0,001 $ par question, donc au plus 0,02 $ par jour au plafond ; le reste (Functions, stockage, Application Insights du projet) reste de l'ordre de quelques centimes par mois.
