# ADR-0010 : glossaire des acronymes défini par les lettres

- **Statut** : accepté.
- **Contexte** : les réponses employent des acronymes du domaine (AIP, EIP, CFS, DQI, FIS, FEF…) que le lecteur d'une direction ne connaît pas toujours. Un glossaire rédigé à la main ou par un modèle exposerait à une définition inventée, alors que l'assistant s'engage sur des réponses prouvées par les lettres.

## Décisions

1. **Source unique : les lettres.** `scripts/build_glossary.py` parcourt les 125 PDF (`data/raw/`) et relève trois formes de définition : « activités importantes pour la protection (AIP) », « AIP (activités importantes pour la protection) » et « AIP : activités importantes pour la protection » (987 définitions relevées).
2. **Orthographe de l'acronyme.** Une définition est retenue quand les initiales de ses mots épellent l'acronyme (petits mots comme « de », « du », « la » optionnels, « sous » compris) ; un complément introduit par un petit mot peut suivre (« … pour la protection **des intérêts** (EIP) », « … suspicion **de fraude** (CFS) », 3 mots au plus). La définition affichée est le texte exact de la lettre.
3. **Accord entre les lettres.** Les formulations d'une même définition (singulier ou pluriel, « centre » ou « centrale ») forment un groupe ; l'acronyme est publié quand le groupe majoritaire réunit au moins 80 % des lettres qui le définissent et au moins 3 fois les lettres du suivant. 13 acronymes aux sens concurrents ne sont pas publiés (DT : « direction technique », « disposition transitoire », « demande de travaux », « demande transitoire » ; RP, END, SMQ, DEA, FCE, MQCA…).
4. **Résultat : 191 acronymes** (`site/glossary.json`), dont 62 définis par au moins 2 lettres et 14 par au moins 10 lettres (ASNR 78 lettres, AIP 69, ASN 48, EIP 46, CFS 33, CT 29). Chaque entrée porte le nombre de lettres qui la définissent, la lettre et la page de la première occurrence.
5. **Affichage.** Dans les réponses, chaque acronyme du glossaire est souligné en pointillé ; au survol ou au focus clavier, l'info-bulle et son libellé accessible affichent directement sa signification, par exemple « activités importantes pour la protection ». Le sigle reste visible dans la réponse ; la lettre et la page restent dans les métadonnées du glossaire pour la traçabilité, sans alourdir l'info-bulle. Les jetons plus longs (XAIP, AIPS, CT1), les références `[lettre, demande]` et les bulles de l'utilisateur restent intacts.

## Vérifications

- Tests `tests/test_glossary.py` : épellation (AIP, CSC, DQI, PV, ASNR), complément après un petit mot, marques de note de bas de page, regroupement des formulations, rejet des sens concurrents, lettre de référence propre et page la plus basse.
- Test sur les lettres réelles (ignoré si `data/raw/` est absent) : chacune des 191 entrées figure mot pour mot sur la page de la lettre citée, à côté de son acronyme.
- Page publiée vérifiée dans Edge : acronymes entourés (y compris en gras et dans les listes), info-bulle au survol et au focus, aucune erreur de console ni de CSP.
