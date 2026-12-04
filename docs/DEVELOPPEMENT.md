# Guide de développement Accio

Accio est un lanceur de jeux Harry Potter sur PC. Il gère l’installation, la bibliothèque, les correctifs, les réglages, les sauvegardes et le lancement. Windows 10 et 11 sont les cibles historiques. Linux utilise Wine ou Proton via umu et dispose d’une AppImage. La migration du poste vers Bazzite est un chantier distinct de la compatibilité du launcher.

## Dépôts et responsabilités

| Dépôt ou dossier | Rôle et liens |
|---|---|
| [AccioLauncher](https://github.com/ludvdber/AccioLauncher) | Application PyQt6. La logique métier est dans `src/core`, l’interface dans `src/ui`, les données embarquées dans `src/data`. `rust/` produit le module Python natif `accio_lecteurs` pour les formats de jeu. |
| `AccioLauncher-import` | Worktree du launcher, branche `feat/import-1.6-page` lors de l’audit du 4 décembre 2026. Vérifier l’état courant et les fichiers non suivis avant d’y travailler. |
| [accio-launcher-games](https://github.com/ludvdber/accio-launcher-games) | Catalogue distant, fichiers de configuration et assets des releases de jeux. Le launcher compare le catalogue distant à sa copie embarquée. L’envoi sur `main` modifie le catalogue que les clients peuvent récupérer. |
| `Harry-Potter-PC-Fix` | Correctif natif C++ et configuration. Identifier la DLL livrée par jeu et par archive. Le numéro de version des sources, le dernier tag du correctif et la version livrée sont trois informations qui peuvent diverger. |
| `accio-moteur` | Espace de travail Rust pour les moteurs réécrits, lecteurs de formats et outils. Pour les intégrations effectives du launcher, vérifier les dépendances dans son propre `rust/`. |
| [accio-launcher-site](https://github.com/ludvdber/accio-launcher-site) | Site statique déployé via GitHub Pages. Ses boutons pointent vers les assets de la dernière release stable du launcher. |
| `Atelier-acciolauncher` | Atelier privé de construction des archives, d’inventaire et d’essais. La copie du poste audité se trouve dans `Tools/accio_fix_atelier`. Voir `LISEZMOI.md`, `REGLES_ATELIER.md`, `etat/` et `notes/`. |
| `Documents/Accio` | Notes de publication et documents de travail du propriétaire. |

Le propriétaire arbitre le périmètre, les comportements visibles, la provenance des éléments distribués et le feu vert des essais réels. Le fichier `notes/DECISIONS_LUDO_2026-11.md` de l’atelier sert d’index historique. Pour une note dont l’attribution est incertaine, vérifier le passage d’origine ou demander un arbitrage sur le point précis. Les analyses de sécurité et les autorisations de redistribution relèvent de validations distinctes. Les dossiers privés restent sur leur support autorisé.

Codex coordonne le développement et les livraisons. Il tient les priorités, répartit les lots, relit les changements et consolide les résultats. Claude Code intervient sur les lots attribués par Ludo ou préparés avec Codex. Avant de modifier quoi que ce soit, il vérifie le dépôt, le worktree et l’état Git. Après son lot, il transmet à Codex les fichiers modifiés, les tests réellement exécutés et les blocages. Ludo garde les décisions produit et le feu vert des essais en jeu et des publications.

## Sources de référence

- Le comportement constaté se vérifie dans le code, les tests, les catalogues et les artefacts à la révision considérée. Pour un état de publication, relever la release et ses assets, ainsi que l’origine des DLL. Pour un état de travail, lire Git dans chaque worktree.
- [Architecture](claude/ARCHITECTURE.md), [cœur](claude/ARCHITECTURE_CORE.md), [interface](claude/ARCHITECTURE_UI.md), [catalogue](claude/CATALOGUE_ET_JEUX.md), [conventions](claude/CONVENTIONS.md) et [règles détaillées](claude/REGLES.md) décrivent les contrats techniques. Consulter la fiche du module avant de le modifier et la tenir à jour s’il change de contrat.
- [Linux et Wine](LINUX.md) décrit le préfixe, les chemins de sauvegarde et les preuves disponibles. Pour un lot moteur, consulter `docs/ARCHITECTURE.md` et `docs/FEUILLE_DE_ROUTE.md` dans le dépôt moteur.
- Un test décrit le comportement observé ou attendu. Un changement du test qui modifie ce contrat demande une justification et une référence à la décision correspondante.

## Conventions de développement

- Python 3.15 pour construire et tester le launcher. Garder les sources parcourues par le fuzz lisibles en Python 3.14 tant que son workflow utilise cette version. Les imports paresseux passent par `src/ui/imports_paresseux.py`. Le jeu de règles Ruff, les dépendances et la portée de Mypy sont dans `pyproject.toml`.
- Interface, code et commentaires respectent le français et les conventions locales. Les traductions de l’interface vivent dans `src/data/i18n/`, celles du catalogue dans son bloc `i18n`. Les langues des jeux sont des données de jeu distinctes des langues du launcher.
- Utiliser `pathlib`, nommer l’encodage des entrées et sorties textuelles et garder `src/core` en Mypy strict. Protéger les appels Windows et fournir le comportement Linux attendu. Le registre passe par `game_registry`, y compris avec Wine.
- Conserver les états et les mutations dans l’orchestrateur. Pour les `QThread`, utiliser un signal métier nommé, déconnecter les signaux symétriquement et garder en vie le fil en cours d’arrêt. Le patron d’annulation appelle `cancel()` puis attend jusqu’à 3 s avant de conserver le fil pour sa fin. Un nouveau fil attend la libération de son fichier partiel. Les dialogues fermables exigent un contrôle de vivacité avant les callbacks tardifs.
- Respecter les helpers existants pour le thème, les polices et la navigation. Consulter les règles Qt, le routage clavier et le contrat du carrousel dans les fiches avant de modifier un écran.
- Le dossier des jeux contient les jeux. Les données du launcher vivent sous `_Launcher`. Le cache suit le chemin d’installation via `cache_pour()`. Utiliser des dossiers de test temporaires pour les sauvegardes, les journaux et la configuration.
- Avant un changement de catalogue, vérifier les contraintes par jeu dans [Catalogue et jeux](claude/CATALOGUE_ET_JEUX.md), notamment `Running.ini`, le réglage `StartupFullscreen` et les paires fichier de langue/DLL de HP1 et HP2, la limite de 60 images/s de HP3 et les différences de fichiers requis et de locale entre les deux parties de HP7, chacune sous `pc`.
- Le remerciement Ko-fi s’affiche une fois, à la première mise à jour installée. Les heures de jeu ne le déclenchent plus. Voir les [conventions](claude/CONVENTIONS.md) et le test d’intégration correspondant.

## Tests

Sous Windows, vérifier que l’interpréteur est bien Python 3.15. Un `python` déjà présent sur le PATH peut pointer vers une autre version. Installer les dépendances de développement et construire `accio_lecteurs` avant la suite. Les contrôles CI incluent aussi la préparation de vgmstream, la géométrie Qt, la construction du binaire et le contrôle de l’exécutable gelé.

```text
python -m pip install -r requirements-dev.txt
python build/module_rust.py
python build/vgmstream.py
python -m ruff check .
python -m mypy
python -m mypy --platform linux
python -m pytest -n 4 --dist loadfile
python -m pytest tests/test_integration_smoke.py
python tools/verifier_i18n_catalogue.py src/data/games.json
python ../accio-launcher-games/tools/verifier_catalogue.py ../accio-launcher-games/games.json --launcher .
```

Vérifier la syntaxe des JSON modifiés et l’absence de clés dupliquées. Les deux catalogues doivent avoir le même contenu pour une même version. Pour un changement d’archive, vérifier le tag, l’asset, sa taille, ses empreintes, la DLL livrée et les versions encore proposées.

Pour les widgets, utiliser `qtbot` et les fixtures existantes. Tester les parcours via la vraie fenêtre lorsque le changement touche le câblage. Les essais d’import automatisés utilisent des copies, dossiers et images synthétiques, des téléchargements simulés et des empreintes contrôlées. Utiliser une racine temporaire courte sous Windows afin de respecter les contraintes de chemin des jeux. Comparer les résultats au dernier run du même commit et à [l’historique des tests](claude/TESTS.md). Consigner les tests sautés et les essais réels encore en attente.

## Publication et feuille de route

La [procédure avant release](AVANT_RELEASE.md) couvre les essais en jeu. Pour Windows, la recette est `build.bat`. Pour Linux, c’est `build.sh`. Le workflow `release.yml` construit et atteste les artefacts et peut créer un brouillon. Le propriétaire autorise la publication. Aligner la version dans `pyproject.toml`, `src/core/config.py`, le badge README et `src/data/nouveautes.json`. Vérifier les dépendances entre releases avant d’exposer le nouveau catalogue.

| Lot | Périmètre et validation |
|---|---|
| 1.5.1 | Stabilisation. Contrôler les assets du catalogue, les binaires de correctif intégrés et les essais ciblés de la release. |
| 1.6, « Apportez votre copie » | Import depuis copie, disque ou image. Réutiliser les fichiers vérifiés, télécharger les éléments manquants prévus, préserver la source du joueur et ses sauvegardes. La page d’import et le cas de la copie Accio existante sont cadrés dans l’atelier. Vérifier la matrice jeu × édition × système et la distribution des langues. |
| 1.6.1 | Quidditch Coupe du Monde et son import, dans un lot distinct. |
| Bazzite | Migration après les imports, Quidditch compris. Valider séparément la restauration et la compatibilité sur une machine réelle. |
| Après | Utiliser la feuille de route interne de l’atelier pour les lots ultérieurs. Le contenu détaillé et son ordre restent en discussion avec le propriétaire. |

Pour la 1.5.1, utiliser la section 1 de `notes/RESTE_A_FAIRE.md` de l’atelier comme liste de départ et vérifier chaque étape sur les révisions et les releases réelles. Préparer les essais des nouveaux correctifs et vérifier l’archive HP2 1.10 avant qu’un catalogue la recommande. Après les essais autorisés, mettre les assets en ligne avant le catalogue qui les référence, puis valider le brouillon Windows et Linux et ses artefacts. Garder la refonte de l’import et ses données dans le lot 1.6.

Le travail d’import s’appuie sur `notes/IMPORT_1.6.md` et ses données par jeu dans l’atelier. La décision du propriétaire du 4 décembre 2026 prévoit que l’import peut fournir l’exécutable de compatibilité autorisé correspondant au jeu et au build cible. La section 0 donne la décision produit et la section 10 décrit l’état du prototype. Avant de livrer, vérifier la référence et l’empreinte de chaque exécutable, la couverture des éditions et le flux de réparation. La mise en ligne de chaque release reste soumise au feu vert du propriétaire.
