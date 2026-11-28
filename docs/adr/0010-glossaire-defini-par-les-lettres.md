# ADR-0010 : glossaire des acronymes défini par les lettres

- **Statut** : accepté.
- **Contexte** : les réponses emploient des acronymes du domaine (AIP, EIP, CFS, DQI, FIS, FEF…) que le lecteur ne connaît pas toujours ; un glossaire rédigé à la main ou par un modèle exposerait à une définition inventée.

## Décisions

1. **Source unique : les lettres.** `scripts/build_glossary.py` parcourt les 125 PDF et relève trois formes de définition : « activités importantes pour la protection (AIP) », « AIP (activités importantes pour la protection) », « AIP : activités importantes pour la protection » (987 définitions relevées).
2. **Orthographe de l'acronyme** : les initiales des mots de la définition épellent l'acronyme (petits mots optionnels) ; un complément introduit par un petit mot peut suivre (3 mots au plus). La définition affichée est le texte exact de la lettre.
3. **Accord entre les lettres** : un acronyme est publié quand sa formulation majoritaire réunit au moins 80 % des lettres qui le définissent et au moins 3 fois celles de la suivante ; 13 acronymes aux sens concurrents ne sont pas publiés (DT, RP, END, SMQ, DEA, FCE, MQCA…).
4. **Résultat** : 191 acronymes (`site/glossary.json`), dont 62 définis par au moins 2 lettres et 14 par au moins 10 (ASNR 78 lettres, AIP 69, ASN 48, EIP 46, CFS 33, CT 29) ; chaque entrée porte le nombre de lettres, la lettre et la page de la première occurrence.
5. **Affichage** : dans les réponses, l'acronyme est souligné en pointillé ; au survol ou au focus clavier, l'infobulle donne sa signification. Les jetons plus longs (XAIP, CT1), les références `[lettre, demande]` et les bulles de l'utilisateur restent intacts.

## Vérifications

- `tests/test_glossary.py` : épellation, complément après un petit mot, regroupement des formulations, rejet des sens concurrents, lettre de référence et page la plus basse.
- Test sur les lettres réelles (ignoré sans `data/raw/`) : chacune des 191 entrées figure mot pour mot sur la page de la lettre citée, à côté de son acronyme.
- Page vérifiée dans Edge : acronymes entourés (y compris en gras et dans les listes), infobulle au survol et au focus, aucune erreur de console ni de CSP.
