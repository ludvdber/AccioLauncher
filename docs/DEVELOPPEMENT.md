# Guide de développement Accio

Accio est un lanceur de jeux Harry Potter sur PC. Il gère l’installation, la bibliothèque, les correctifs, les réglages, les sauvegardes et le lancement. Windows 10 et 11 sont les cibles historiques. Linux utilise Wine ou Proton via umu et dispose d’une AppImage. Accio ne distribue aucun jeu : il part de la copie du joueur et la corrige.

## Dépôts et responsabilités

| Dépôt ou dossier | Rôle et liens |
|---|---|
| [AccioLauncher](https://github.com/ludvdber/AccioLauncher) | Application PyQt6. La logique métier est dans `src/core`, l’interface dans `src/ui`, les données embarquées dans `src/data`. Les formats de jeu se lisent par `accio_lecteurs`, module natif publié par le dépôt `accio-lecteurs`. |
| [accio-launcher-games](https://github.com/ludvdber/accio-launcher-games) | Catalogue distant, tables d’empreintes de l’import, fichiers de configuration et bandes-annonces. Le launcher compare le catalogue distant à sa copie embarquée. L’envoi sur `main` modifie le catalogue que les clients peuvent récupérer. |
| `Harry-Potter-PC-Fix` | Correctif natif C++ et configuration. Identifier la DLL livrée par jeu et par archive. Le numéro de version des sources, le dernier tag du correctif et la version livrée sont trois informations qui peuvent diverger. |
| `accio-moteur` | Espace de travail Rust privé pour les moteurs réécrits, lecteurs de formats et outils. Le launcher n’en dépend pas. |
| [accio-lecteurs](https://github.com/ludvdber/accio-lecteurs) | Dépôt public des lecteurs de formats des jeux, en Rust, utilisables hors du launcher. Le launcher installe sa roue publiée, version et empreintes figées dans `build/module_rust.py`. Un lecteur se corrige là-bas, puis une nouvelle version se fige ici. |
| [accio-launcher-site](https://github.com/ludvdber/accio-launcher-site) | Site statique déployé via GitHub Pages. Ses boutons pointent vers les assets de la dernière release stable du launcher. |
| `Atelier-acciolauncher` | Atelier privé de construction des archives, d’inventaire et d’essais. La copie du poste audité se trouve dans `Tools/accio_fix_atelier`. Voir `LISEZMOI.md`, `REGLES_ATELIER.md`, `etat/` et `notes/`. |
| `Documents/Accio` | Notes de publication et documents de travail du propriétaire. |

Le propriétaire arbitre le périmètre, les comportements visibles, la provenance des éléments distribués et le feu vert des essais réels. Le fichier `notes/DECISIONS_LUDO_2026-11.md` de l’atelier sert d’index historique. Pour une note dont l’attribution est incertaine, vérifier le passage d’origine ou demander un arbitrage sur le point précis. Les analyses de sécurité et les autorisations de redistribution relèvent de validations distinctes. Les dossiers privés restent sur leur support autorisé.

Ludo tient les priorités et attribue les lots. Claude Code les réalise ; Codex vient en aide quand il faut, pour un lot ou une relecture. Avant de modifier quoi que ce soit, l’assistant vérifie le dépôt, le worktree et l’état Git. Après son lot, il transmet à Ludo les fichiers modifiés, les tests réellement exécutés et les blocages. Ludo garde les décisions produit et le feu vert des essais en jeu et des publications.

## Sources de référence

- Le comportement constaté se vérifie dans le code, les tests, les catalogues et les artefacts à la révision considérée. Pour un état de publication, relever la release et ses assets, ainsi que l’origine des DLL. Pour un état de travail, lire Git dans chaque worktree.
- [Architecture](claude/ARCHITECTURE.md), [cœur](claude/ARCHITECTURE_CORE.md), [interface](claude/ARCHITECTURE_UI.md), [catalogue](claude/CATALOGUE_ET_JEUX.md), [conventions](claude/CONVENTIONS.md) et [règles détaillées](claude/REGLES.md) décrivent les contrats techniques. Consulter la fiche du module avant de le modifier et la tenir à jour s’il change de contrat.
- [Linux et Wine](LINUX.md) décrit le préfixe, les chemins de sauvegarde et les preuves disponibles. Pour un lot moteur, consulter `ARCHITECTURE.md` et `FEUILLE_DE_ROUTE.md`, dans le dossier `docs` du dépôt moteur.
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

Sous Windows, vérifier que l’interpréteur est bien Python 3.15. Un `python` déjà présent sur le PATH peut pointer vers une autre version. Installer les dépendances de développement et poser `accio_lecteurs` avant la suite. Les contrôles CI incluent aussi la préparation de vgmstream, la géométrie Qt, la construction du binaire et le contrôle de l’exécutable gelé.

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

Vérifier la syntaxe des JSON modifiés et l’absence de clés dupliquées. Les deux catalogues doivent avoir le même contenu pour une même version. Pour un changement de paquet, vérifier le tag, l’asset, sa taille, ses empreintes, la DLL livrée et les versions encore proposées.

Pour les widgets, utiliser `qtbot` et les fixtures existantes. Tester les parcours via la vraie fenêtre lorsque le changement touche le câblage. Les essais d’import automatisés utilisent des copies, dossiers et images synthétiques, des téléchargements simulés et des empreintes contrôlées. Utiliser une racine temporaire courte sous Windows afin de respecter les contraintes de chemin des jeux. Comparer les résultats au dernier run du même commit et à [l’historique des tests](claude/TESTS.md). Consigner les tests sautés et les essais réels encore en attente.

## Publication

La [procédure avant release](AVANT_RELEASE.md) couvre les essais en jeu. Pour Windows, la recette est `build.bat`. Pour Linux, c’est `build.sh`. Le workflow `release.yml` construit et atteste les artefacts et peut créer un brouillon. Le propriétaire autorise la publication. Aligner la version dans `pyproject.toml`, `src/core/config.py`, le badge README et `src/data/nouveautes.json`. Vérifier les dépendances entre releases avant d’exposer le nouveau catalogue.

Le contenu et l’ordre des prochaines versions sont décidés par le propriétaire et restent dans l’atelier (`notes/RESTE_A_FAIRE.md`). Rien de cela ne s’écrit dans un dépôt public, un ticket ou une PR.

Pour une version, vérifier chaque étape de la liste de départ sur les révisions et les releases réelles. Préparer les essais des nouveaux correctifs et vérifier chaque archive ou paquet avant qu’un catalogue le recommande. Après les essais autorisés, mettre les assets en ligne avant le catalogue qui les référence, puis valider le brouillon Windows et Linux et ses artefacts.

L’import s’appuie sur `notes/IMPORT_1.6.md` (section 0 : décision produit) et sur ses données par jeu dans l’atelier ; son état est dans `notes/IMPORT_1.6_SUITE.md`. La décision du propriétaire du 4 décembre 2026 prévoit que l’import peut fournir l’exécutable de compatibilité autorisé correspondant au jeu et au build cible. Avant de livrer un changement d’import, vérifier la référence et l’empreinte de chaque exécutable, la couverture des éditions et le flux de réparation. La mise en ligne de chaque release reste soumise au feu vert du propriétaire.
