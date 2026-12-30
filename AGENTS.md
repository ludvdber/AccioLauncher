# Accio Launcher

Lis le [guide commun de développement](docs/DEVELOPPEMENT.md) avant de travailler sur Accio. Il indique les dépôts, les sources de référence, les décisions produit, les vérifications et les responsabilités de publication.

- Vérifie la branche, le worktree et l’état Git avant toute écriture. Préserve les modifications du propriétaire et des autres sessions, y compris les fichiers non suivis.
- Garde chaque lot sur sa branche et dans sa PR. L’import est dans `main` depuis la 1.6.0 : son cadrage est dans `notes/IMPORT_1.6.md` de l’atelier, son état dans `notes/IMPORT_1.6_SUITE.md`.
- L’import lit la source originale du joueur. Toute extraction, pose, réparation ou mise à jour écrit dans une destination distincte et préserve les sauvegardes.
- Vérifie les faits sur les révisions et artefacts concernés. Les souvenirs d’assistants restent des pistes à corroborer. Signale les choix qui attendent une décision du propriétaire.
- Demande l’autorisation du propriétaire avant une publication ou un essai en jeu. Lui seul fusionne dans `main` des dépôts publics (launcher, catalogue, site, `accio-lecteurs`) et publie une release : les assistants travaillent sur une branche et ouvrent une PR.
- Ne lis pas en entier `docs/claude/ARCHITECTURE_CORE.md`, `ARCHITECTURE_UI.md`, `REGLES.md` ni `CATALOGUE_ET_JEUX.md` (480 Ko à eux quatre) : cherche-y le nom du module, du champ ou du réglage touché, et lis ce passage. Dans l’atelier, `doc.py <cible> <mots>` rend le bon paragraphe.
