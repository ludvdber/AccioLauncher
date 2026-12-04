# Accio Launcher

Lis le [guide commun de développement](docs/DEVELOPPEMENT.md) avant de travailler sur Accio. Il indique les dépôts, les sources de référence, les décisions produit, les vérifications et les responsabilités de publication.

- Vérifie la branche, le worktree et l’état Git avant toute écriture. Préserve les modifications du propriétaire et des autres sessions, y compris les fichiers non suivis.
- Garde les lots 1.5.1, 1.6 et 1.6.1 distincts. Pour un travail concernant l’import 1.6, vérifie d’abord le worktree `AccioLauncher-import` et ses sauvegardes. Une partie du moteur d’import est déjà présente sur `main`.
- L’import lit la source originale du joueur. Toute extraction, pose, réparation ou mise à jour écrit dans une destination distincte et préserve les sauvegardes.
- Vérifie les faits sur les révisions et artefacts concernés. Les souvenirs d’assistants restent des pistes à corroborer. Signale les choix qui attendent une décision du propriétaire.
- Demande l’autorisation du propriétaire avant une publication ou un essai en jeu. Le propriétaire fait les commits et les envois du launcher, du catalogue et du site, sauf demande explicite pour l’action concernée.
