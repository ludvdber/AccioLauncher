# Audit par mutations, fuzzing et propriétés (2026-11-18)

Pour : Ludo, et les sessions qui reprendront ces tests. Fait sous Linux (Ubuntu 24.04, 4 cœurs), Python 3.15.2 pour
la suite et les mutations, Python 3.14.10 pour Atheris (comme `fuzz.yml`). **Aucun fichier de `src/` ni aucun test
existant n'a été modifié** : seulement des fichiers de test NEUFS et ce rapport. Chaque bug trouvé est prouvé par un
test `xfail(strict=True)` ; son correctif est proposé ici, **non appliqué**, mais il a été essayé dans une copie
jetable du dépôt (§ 6).

---

## En bref

**Verdict : la suite est solide là où le projet l'attendait (les barrières écrites après un incident tiennent),
mais elle vérifiait surtout que ce qui est VALIDE passe, beaucoup moins que ce qui est DOUTEUX est refusé.** Le
fuzzing a trouvé **9 bugs réels**, dont **un grave** : une coquille dans un numéro de version du catalogue distant
(un « ² » au lieu d'un « 2 ») ferait planter le launcher **à chaque démarrage** chez tous ceux qui ont ce jeu
installé, jusqu'à la correction du catalogue.

| | Avant | Après |
|---|---|---|
| Tests de la suite (Linux, utilisateur normal) | 4995 réussis, 48 sautés | **5422 réussis, 48 sautés, 15 xfail stricts**, 0 échec (avec hypothesis installé) |
| Bugs réels prouvés (`xfail` strict) | — | **9** (1 grave, 4 moyens, 4 faibles) |
| Mutants tués, 14 modules à risque retravaillés | 1066/1644 (64 %) | **1410/1644 (85 %)** |
| Mutants tués, tout `src/core` | 3220/5817 (55 %), 52 modules mesurés | 3564/5817 (61 %) |
| Fuzzing | 4 cibles, 2 min chacune en CI | 9 cibles, **≥ 30 min chacune** ici (108 millions d'entrées) |

**Ce que tu dois faire** : appliquer les correctifs du § 6 (54 lignes dans 7 fichiers de `src/core`, tous essayés :
ils font passer les 15 tests `xfail` et ne cassent aucun test existant), en commençant par **B1**. Puis ajouter
`hypothesis` aux dépendances de test (§ 7), sans quoi les tests de propriétés sont sautés en CI.

---

## 1. Les bugs, du plus grave au moins grave

Gravité : **haute** = plante le launcher pour tout le monde sur une donnée distante ; **moyenne** = plante une page ou
une action, ou perd des données, sur une donnée qu'on reçoit ; **faible** = résultat faux ou cas très improbable.
Le test qui prouve chaque bug est dans `tests/test_fuzz_entrees.py` (classe `TestBugBn…`).

| N° | Gravité | Où | Ce qui le déclenche | Ce qui se passe | Trouvé par |
|---|---|---|---|---|---|
| **B1** | **haute** | `src/core/version_utils.py:12` | une version « 1.² » (ou de plus de 4300 chiffres) dans le catalogue DISTANT ; la validation l'accepte | `int("²")` lève `ValueError` dans `update_disponible`, appelé sans `try` par la fenêtre principale (`main_window.py:298` et `:358`, `carousel_item.py:200`) : **plantage à chaque démarrage** pour qui a ce jeu installé, le catalogue étant mis en cache | fuzzing (`fuzz_maj`), confirmé à la main |
| **B9** | moyenne | `src/core/folio_hp3.py:81`, `:92`, `:101` | une sauvegarde de HP3 abîmée (ou d'une autre version) dont `FoundStatus` est un TABLEAU de structures ; entrée minimale de 741 octets gardée dans `tests/fuzz/corpus/sauvegardes/` | `ValueError` au déballage ; la page Folio (`folio_jeux.py:221`), le résumé de partie, la reprise et la discographie l'appellent sans `try` : **plantage à chaque ouverture** tant que le fichier est là | fuzzing (`fuzz_sauvegardes`, après 24 min et 10 millions d'entrées) |
| **B2** | moyenne | `src/core/partage_sauvegardes.py:244` | un paquet de sauvegarde partagé (reçu d'un autre joueur) dont les données compressées sont abîmées : deflate (`zlib.error`) ou **Zstandard** (`ZstdError`, lu par `zipfile` depuis Python 3.14) | « Importer » (`copies_dialog.py:376`, sans `try`) ouvre le **rapport de plantage** au lieu de « Sauvegarde non importée » | à la main, puis le fuzzing (`fuzz_paquet`) a trouvé la variante zstd |
| **B3** | moyenne | `src/core/i18n.py:75` | un fichier de langue dans `_Launcher/i18n/` très imbriqué (`[[[[…`, 100 000 niveaux) | `RecursionError` non rattrapée (le catalogue et la mise à jour la rattrapent, pas les langues) : **le launcher ne démarre plus** tant que le fichier est là | lecture du code, prouvé |
| **B7** | moyenne | `src/core/i18n.py:90` | une traduction déposée dans `_Launcher/i18n/` dont les `{}` ne correspondent pas (« {n} games installed » pour « {} jeux installés ») | `KeyError` au `.format()` de l'appelant (`settings_panel.py:755`) : plantage de la page Paramètres. Le contrôle des `{}` (`test_placeholders_preserves`) ne vaut que pour les fichiers LIVRÉS | lecture du code, prouvé |
| **B6** | faible | `src/core/pre_launch.py:226`, `:265` | une clé d'INI du catalogue avec une espace en trop (« Reconfig  »), que la validation accepte | la clé n'est jamais reconnue : **chaque lancement AJOUTE une ligne** au `HP.ini`, et la vraie clé ne change pas | fuzzing (`fuzz_ini`), réduit à cette coquille réaliste |
| **B5** | faible | `src/core/reglages_conserves.py:89` contre `:114` | un `d3d9.ini` aux fins de ligne MÊLÉES (CRLF et LF), ou avec un `\r` seul, au moment d'un changement de version | `fusionner` découpe sur la fin de ligne du fichier, `valeurs` sur `splitlines` : une clé de `[B]` reçoit la valeur de la même clé de `[A]`, ou la fin d'une ligne disparaît (`"[A]\r\nK=1\n[B]\r\nK=2\r\n"` fusionné avec lui-même devient `…K=1…K=1`) | fuzzing (`fuzz_ini`, deux variantes) |
| **B8** | faible | `src/core/compat.py:120` | un dossier `GE-Proton10-34¹` (avec un fichier `proton`) dans `compatibilitytools.d` | `int("¹")` lève dans `proton_installe`, donc dans `compat.lanceur()` : sous Linux, **le launcher ne démarre plus** tant que le dossier garde ce nom. Même racine que B1 | propriété hypothesis |
| **B4** | faible | `src/core/pre_launch.py:246` | une valeur de patch d'INI contenant `\x0b`, `\x0c` ou `\x1c` | la garde ne refuse que `\r` et `\n` ; `lire_cle_ini` coupe sur ces caractères (`str.splitlines`) : valeur écrite, puis relue coupée, et réécrite à chaque lancement. Le jeu, lui, ne coupe pas | fuzzing (`fuzz_ini`) |

Aucun de ces bugs ne permet d'écrire hors des dossiers permis : les barrières de sécurité (chemins du catalogue,
Zip Slip, liens, registre) ont tenu **plus de 30 minutes de fuzzing chacune sans un seul écart** (§ 3).

---

## 2. Ce qui reste fragile

Sans défaut prouvé ici, mais à surveiller :

- **Noms réservés de Windows incomplets** (`chemins.est_peripherique`) : `COM¹`, `COM²`, `COM³`, `LPT¹`, `LPT²`,
  `LPT³` (chiffres en exposant) et `CONIN$`, `CONOUT$` sont réservés par Windows et passent la barrière
  (`refus_de_chemin("HP1/COM¹.txt")` rend `None`). Effet sous Windows NON mesuré (pas de Windows ici).
- **Clés et sections d'INI du catalogue non validées dans leur FORME** : `resolution`, `difficulty` et les patchs
  `ini_patches` gardent les espaces autour d'une clé (B6 en est le symptôme), et une clé commençant par `[` serait
  écrite comme un en-tête de section (relevé par le fuzzing, écarté du harnais car aucune clé réelle n'a cette forme).
  Le correctif de B6 propose une validation `^[A-Za-z0-9_.]+$`.
- **`reglages_conserves.fusionner` et les clés en double** : seule la PREMIÈRE occurrence d'une clé est reprise,
  et elle remplace toutes les suivantes de la même section. Sans effet sur les fichiers concernés aujourd'hui
  (`d3d9.ini`, `dgVoodoo.conf`, sans doublons), mais à ne jamais appliquer à un `.ini` d'Unreal, où `Paths=`,
  `EditPackages=` se répètent.
- **Un test qui dépend de l'ordre** : `tests/test_manette_nav.py::TestDansLaVraieFenetre::test_un_rail_exclusif_s_atteint_en_entier_et_se_quitte_par_ses_bords`
  passe avec `-n auto` mais **échoue en un seul processus** (deux fois sur deux, en jouant toute la suite). Il a été
  écarté des mutations (sinon il « tuait » des mutants sans rapport).
- **Taille de bande-annonce** : `size_mb: true` est accepté et vaut 1 (`isinstance(True, int)`), alors que les
  autres champs du catalogue refusent les booléens. Sans conséquence aujourd'hui.

---

## 3. Le fuzzing

Atheris 3.1.0 sous Python 3.14.10 (Atheris n'a pas de paquet 3.15, comme le dit `fuzz.yml`). Cinq cibles NEUVES dans
`tests/fuzz/`, plus les quatre de `fuzz/` relancées avec des amorces piégées. Chaque cible a tourné **au moins
30 minutes** ; une cible arrêtée par un bug a été relancée pour 30 minutes complètes après avoir écarté ce bug
(liste `CONNUS` de `tests/fuzz/_commun.py`).

| Cible | Ce qu'elle lit | Durée totale | Entrées | Plantages |
|---|---|---|---|---|
| `fuzz_sauvegardes` (neuve) | sauvegardes HP1 à HP7 lues par le Folio, `accio_morts.tsv` | 24 min + 30 min | 18,6 millions | **B9** |
| `fuzz_paquet` (neuve) | paquets de sauvegarde partagés (zip, fichier seul) | 19 min + 30 min | 1,1 million | **B2** (variante zstd) |
| `fuzz_ini` (neuve) | INI des jeux : patch du lancement, `d3d9.ini`, fusion des réglages, `lecture_ini` ; encodages, BOM, UTF-16, CR seuls, lignes géantes, sections en double | 3 min + 30 min (et des essais courts après chaque trouvaille) | 1,0 million | **B4**, **B5** (deux variantes), **B6** |
| `fuzz_langue` (neuve) | fichiers de langue du joueur | 30 min | 3,4 millions | aucun (B3 écarté d'office) |
| `fuzz_maj` (neuve) | réponse de GitHub (releases, assets, empreintes), versions | 30 min | 46,2 millions | **B1** |
| `fuzz_archive` (existante) | noms d'entrée d'archive : `../`, absolus, UNC, `\\?\`, noms réservés, flux NTFS, octet nul… (22 amorces piégées) | 30 min | 17,3 millions | aucun |
| `fuzz_catalogue` (existante) | catalogue distant | 30 min | 1,2 million | aucun |
| `fuzz_registre` (existante) | `.reg` du registre | 30 min | 15,5 millions | aucun |
| `fuzz_ea` (existante) | archives EA (`.big`) | 30 min | 3,6 millions | aucun |

Rejouer une cible : `python tests/fuzz/amorces.py corpus` puis
`python tests/fuzz/fuzz_sauvegardes.py corpus/sauvegardes -max_total_time=1800`. Les entrées qui ont fait planter
sont gardées : réduites et écrites en clair dans les tests (`TestBug…`), ou en fichier quand elles ne se réduisent pas
(`tests/fuzz/corpus/sauvegardes/hp3_foundstatus_en_tableau.bin`, 741 octets : les décalages de l'en-tête du paquet
Unreal empêchent de descendre plus bas). Les invariants vérifiés sont écrits dans `tests/fuzz/entrees.py`, rejoués par
`tests/test_fuzz_entrees.py::TestInvariants` sur 50 entrées connues (sauvegardes abîmées, paquets vides, JSON tordus,
INI à BOM, UTF-16, CR seuls, sections en double, ligne de 100 000 caractères…).

---

## 4. Les mutations

### Comment

Un **mutant** est une copie du code où l'on a glissé UN petit bug (un `<` devenu `<=`, un `and` devenu `or`, un `return
x` devenu `return None`, un `continue` devenu `break`, un nombre augmenté de 1). On lance les tests : s'ils échouent,
le mutant est **tué** (les tests auraient vu ce bug) ; s'ils passent, il **survit** (un bug de ce genre passerait
inaperçu). Le score est la part des mutants tués.

- **Outil** : mutmut 3.8.1 (la seule version installable sous 3.15) **refuse ce dépôt** : « Failed trampoline hit.
  Module name starts with `src.`, which is invalid » — tout le projet importe `src.core.…`. D'où un mutateur écrit
  pour l'occasion, `tests/fuzz/mutants.py` (dans l'esprit du `mutants.py` de l'atelier) : une mutation à la fois,
  recousue dans le TEXTE d'origine (les commentaires restent : des tests lisent le source), et seuls les tests qui
  EXÉCUTENT la ligne mutée sont relancés (carte de couverture par test).
- **Piège de mesure trouvé en route** : sous Python 3.14+, coverage enregistre par `sys.monitoring`, qui DÉSACTIVE le
  suivi d'une ligne après sa première exécution : la carte « quel test exécute quelle ligne » ne contenait que
  1 082 contextes sur ~14 000. Refaite avec `COVERAGE_CORE=ctrace` (13 900 contextes).
- **Limites, dites franchement** : au plus 200 tests par mutant (le fichier de test du module d'abord, puis ceux qui
  l'importent) — sans plafond, un survivant de `game_data` relançait toute la suite (6 min) ; un mutant « survivant »
  l'est donc face aux 200 tests les plus proches. Les lignes exécutées à l'IMPORT (constantes, tables de niveau
  module) n'ont pas de test rattaché dans la carte : elles sont rejouées avec les fichiers de test qui importent le
  module (passe « avant, méthode corrigée » du tableau). Jamais mutés : les appels de journal, les annotations de type,
  les docstrings.
- **Équivalents** : un mutant qui ne change rien d'observable (un message de journal, une constante de politique que
  les tests lisent au lieu de la figer, `frozen=True` d'une dataclass jamais modifiée, une branche Windows sous Linux,
  un `return False` devenu `return None` quand l'appelant ne teste que la vérité) n'est pas un trou des tests. Chacun
  de ceux qui restent dans les modules retravaillés est relevé avec sa raison (`tests/fuzz/…` ne les garde pas ; la
  liste est au § 4.3).

### 4.1 Les modules à risque, avant et après

« Avant » : la suite actuelle. « Après » : la suite actuelle + les nouveaux tests (`tests/test_mutants_*.py`,
`tests/test_fuzz_entrees.py`). Ce qui reste après est presque entièrement fait d'équivalents (dernière colonne).

| Module | Mutants | Tués avant | Tués après |
|---|---|---|---|
| `game_data` | 92 | 59 (64 %) | 76 (82 %) |
| `catalogue_blocs` | 364 | 216 (59 %) | 319 (87 %) |
| `chemins` | 28 | 20 (71 %) | 27 (96 %) |
| `downloader` | 155 | 76 (49 %) | 111 (71 %) |
| `self_update` | 67 | 53 (79 %) | 58 (86 %) |
| `extractors` | 115 | 89 (77 %) | 98 (85 %) |
| `updater` | 141 | 88 (62 %) | 122 (86 %) |
| `ecriture_atomique` | 6 | 2 (33 %) | 6 (100 %) |
| `pre_launch` | 115 | 79 (68 %) | 105 (91 %) |
| `lecture_ini` | 22 | 17 (77 %) | 22 (100 %) |
| `reglages_correctif` | 312 | 237 (75 %) | 266 (85 %) |
| `reglages_graphiques` | 63 | 43 (68 %) | 50 (79 %) |
| `reglages_conserves` | 41 | 37 (90 %) | 40 (97 %) |
| `config` | 123 | 50 (40 %) | 110 (89 %) |
| **Total (14 modules)** | **1644** | **1066 (64 %)** | **1410 (85 %)** |

NB : pour `config`, une partie du gain vient du correctif de méthode (lignes exécutées à l'import, rejouées avec les fichiers de test qui importent le module), pas seulement des nouveaux tests.

### 4.2 Tout `src/core`

**Partiel : 52 modules sur 100 mesurés** (campagne arrêtée faute de budget de calcul ; les 48 restants, surtout les lecteurs de modèles 3D et de textures, `folio_hp2` à `hp7`, `compat`, `game_manager`, `game_registry`, `i18n`, sont à mesurer avec la commande du § 7). « Après » ne compte les nouveaux tests que pour les modules retravaillés.

| Module | Mutants | Exécutés par un test | Tués avant | Tués après | Équivalents relevés |
|---|---|---|---|---|---|
| `game_data` | 92 | 81 | 59 (64 %) | 76 (83 %) | 16 |
| `catalogue_blocs` | 364 | 327 | 216 (59 %) | 319 (88 %) | 38 |
| `chemins` | 28 | 21 | 20 (71 %) | 27 (96 %) | 0 |
| `json_garde` | 6 | 5 | 5 (83 %) | 5 (83 %) | 0 |
| `downloader` | 155 | 141 | 76 (49 %) | 111 (72 %) | 43 |
| `self_update` | 67 | 58 | 53 (79 %) | 58 (87 %) | 5 |
| `extractors` | 115 | 106 | 89 (77 %) | 98 (85 %) | 17 |
| `updater` | 141 | 130 | 88 (62 %) | 122 (87 %) | 18 |
| `signature` | 4 | 3 | 2 (50 %) | 2 (50 %) | 0 |
| `ecriture_atomique` | 6 | 5 | 2 (33 %) | 6 (100 %) | 0 |
| `pre_launch` | 115 | 107 | 79 (69 %) | 105 (91 %) | 8 |
| `lecture_ini` | 22 | 19 | 17 (77 %) | 22 (100 %) | 0 |
| `reglages_correctif` | 312 | 292 | 237 (76 %) | 266 (85 %) | 0 |
| `reglages_graphiques` | 63 | 51 | 43 (68 %) | 50 (79 %) | 0 |
| `reglages_conserves` | 41 | 41 | 37 (90 %) | 40 (98 %) | 0 |
| `reglages_table` | 261 | 0 | 0 (0 %) | 0 (0 %) | 0 |
| `config` | 123 | 74 | 50 (41 %) | 110 (89 %) | 0 |
| `config_cassee` | 40 | 38 | 29 (72 %) | 29 (72 %) | 0 |
| `folio` | 233 | 179 | 143 (61 %) | 143 (61 %) | 0 |
| `folio_hp2` | 173 | 145 | 106 (61 %) | 106 (61 %) | 0 |
| `folio_hp3` | 153 | 108 | 87 (57 %) | 87 (57 %) | 0 |
| `folio_hp5` | 125 | 68 | 43 (34 %) | 43 (34 %) | 0 |
| `manette` | 217 | 101 | 86 (40 %) | 86 (40 %) | 0 |
| `manette_lecture` | 168 | 114 | 79 (47 %) | 79 (47 %) | 0 |
| `mouvements` | 67 | 64 | 57 (85 %) | 57 (85 %) | 0 |
| `nouveautes` | 35 | 30 | 28 (80 %) | 28 (80 %) | 0 |
| `octets_gardes` | 18 | 13 | 11 (61 %) | 11 (61 %) | 0 |
| `phonographe` | 174 | 158 | 128 (74 %) | 128 (74 %) | 0 |
| `preparation_wine` | 65 | 53 | 42 (65 %) | 42 (65 %) | 0 |
| `progression` | 58 | 55 | 46 (79 %) | 46 (79 %) | 0 |
| `reglages_image` | 27 | 21 | 20 (74 %) | 20 (74 %) | 0 |
| `reparation_config` | 26 | 24 | 22 (85 %) | 22 (85 %) | 0 |
| `reprise` | 38 | 28 | 24 (63 %) | 24 (63 %) | 0 |
| `reseau` | 5 | 5 | 5 (100 %) | 5 (100 %) | 0 |
| `resolution_jeu` | 228 | 170 | 116 (51 %) | 116 (51 %) | 0 |
| `scolarite` | 22 | 20 | 19 (86 %) | 19 (86 %) | 0 |
| `season` | 68 | 12 | 12 (18 %) | 12 (18 %) | 0 |
| `sons_cartes_hp4` | 219 | 193 | 125 (57 %) | 125 (57 %) | 0 |
| `speed_tracker` | 31 | 27 | 7 (23 %) | 7 (23 %) | 0 |
| `stats` | 143 | 129 | 100 (70 %) | 100 (70 %) | 0 |
| `succes` | 169 | 143 | 71 (42 %) | 71 (42 %) | 0 |
| `system_checks` | 111 | 76 | 71 (64 %) | 71 (64 %) | 0 |
| `texte_ue1` | 405 | 362 | 230 (57 %) | 230 (57 %) | 0 |
| `textures_ue1` | 375 | 303 | 219 (58 %) | 219 (58 %) | 0 |
| `thread_utils` | 13 | 8 | 5 (38 %) | 5 (38 %) | 0 |
| `touches_correctif` | 156 | 64 | 58 (37 %) | 58 (37 %) | 0 |
| `trailers` | 45 | 37 | 32 (71 %) | 32 (71 %) | 0 |
| `vgmstream` | 55 | 42 | 35 (64 %) | 35 (64 %) | 0 |
| `videos_lancement` | 14 | 13 | 12 (86 %) | 12 (86 %) | 0 |
| `vp6_ea` | 74 | 72 | 54 (73 %) | 54 (73 %) | 0 |
| `win_taskbar` | 30 | 8 | 6 (20 %) | 6 (20 %) | 0 |
| `win_utils` | 122 | 29 | 19 (16 %) | 19 (16 %) | 0 |
| **Total (52 modules)** | **5817** | **4373** | **3220 (55 %)** | **3564 (61 %)** | **145** |


### 4.3 Ce que les nouveaux tests vérifient désormais (les survivants qui comptaient)

- **Catalogue distant** (`catalogue_blocs`, 216 → 319 tués sur 364) : chaque validateur « tout ou rien » essayé avec
  UNE seule raison de refuser à la fois (registre de la manette, registre des langues, fichiers de langue,
  sauvegardes, surcharges de DLL, bandes-annonces, résolution, difficulté), et chaque borne À la limite et juste après
  (8 dossiers, 16 DLL, 64 caractères, 24 caractères de touche, 30 s, emplacement 9, année 7, 1000 images/s). Un bloc
  `controller_registry` VALIDE n'était même jamais lu par un test.
- **`game_data`** : `dpi_aware` (qui change la façon de lancer HP7) n'est activé que par `true` ; le catalogue en
  cache n'est préféré que s'il est STRICTEMENT plus récent, même d'un cran, et jamais s'il est vide.
- **Téléchargeur** (`downloader`, 76 → 111) : une reprise en HTTP 206 est acceptée du PREMIER coup (une requête), une
  reprise après 416 en deux, pas trois ; trois tentatives, attentes doublées, aucune après la dernière ; un fichier
  pile au plafond passe, un octet de plus non ; une vérification annulée n'annonce jamais « terminé ». Plusieurs
  mutants « réussissaient » en retéléchargeant TOUT le fichier : les tests comptent maintenant les requêtes.
- **Mise à jour** (`updater`, 88 → 122) : catalogue jamais en `http://` ; page de release ouverte seulement sur
  github.com ; même version pas proposée, un cran de plus proposé ; « hors ligne » seulement si AUCUN serveur n'a
  répondu (un faux « hors ligne » désactive le téléchargement d'un joueur connecté).
- **INI des jeux** (`pre_launch`, 79 → 105 ; `reglages_correctif`, 237 → 266) : le fichier écrit comparé OCTET POUR
  OCTET (une ligne finissant par « ] » n'est pas une section, un doublon n'est remplacé qu'une fois, une clé ajoutée
  tombe après la dernière ligne non vide de SA section) ; le repli D3D11 ne s'applique que si le patch en a un, vise
  D3D11 et que la carte ne l'a pas ; `ecrire_cle_ini` ne dit « écrit » que s'il a écrit ; le plafond d'images/s suit
  la limite.
- **Archives** (`extractors`, 89 → 98) : un dossier de jeu qui est LUI-MÊME un lien, un lien cassé, `followlinks=False`.
- **Petits modules d'écriture** : `chemins` 20 → 27/28 (une remontée après un « . » ou un « // » : un `continue`
  devenu `break` laissait passer `./../evil.dll`), `ecriture_atomique` 2 → 6/6, `lecture_ini` 17 → 22/22.
- **Auto-mise à jour** (`self_update`, 53 → 58) : depuis les sources, jamais d'AppImage « courante » même si
  `$APPIMAGE` est posé ; la nouvelle AppImage en 0755 ; la relance dans sa propre session ; un échec dit « non ».
- **Config** : un `config.json` d'une version ancienne (sans les clés récentes) donne chaque défaut, dont ceux qui
  engagent (pas de bande-annonce sans accord, un seul merci Ko-fi).
- **Folio HP1** : propriété absente = 0, bornes des cartes, format de `GameSaveInfo`.

### 4.4 Équivalents relevés

- `game_data` : 16 — frozen/slots de dataclass : rien d'observable ; longueur de troncature d'un message d'erreur ; message de journal seulement ; valeur par défaut d'un champ que from_dict fournit toujours
- `extractors` : 17 — branche Windows seulement (sous Linux, non exercée) ; constante de délai ou de taille de tampon ; message d'erreur affiché (filtre des lignes de 7-Zip) ; nettoyage d'un processus déjà fini à l'annulation ; seconde barrière : check_path_traversal résout déjà les entrées zip à travers les liens
- `self_update` : 5 — branche Windows seulement
- `updater` : 18 — chaîne vide contre None, toutes deux écartées ; constante (plafond, taille de tampon, nombre de lignes) ; message de journal seulement ; réponse 403 : raise_for_status lève de toute façon, même résultat ; valeur initiale remise à zéro par run() ; étiquette non texte : l'exception est rattrapée, même résultat
- `pre_launch` : 8 — arrêt garanti par l'en-tête de section ; branche Windows seulement ; clé vide : le catalogue n'en a jamais ; message de journal seulement
- `catalogue_blocs` : 38 — frozen/slots de dataclass : rien d'observable ; message de journal seulement ; même résultat des deux côtés de la borne (0 refusé ou accepté donne 0) ; valeur par défaut d'un champ toujours fourni par le parseur
- `downloader` : 43 — annulation : l'appelant revérifie l'annulation juste après ; cadence d'affichage de la progression ; constante de politique (tentatives, attente, taille de bloc) : les tests lisent la constante ; message de journal seulement ; même dernier composant (rsplit maxsplit) ; pas de vérification sans empreinte (déjà couvert par la constante) ; total de progression ou plafond re-vérifié pendant le flux (même résultat) ; unlink(missing_ok) sur un fichier qui existe toujours à cet endroit ; valeur par défaut d'un argument toujours fourni ; vérification supplémentaire d'une part déjà gardée (même résultat)

---

## 5. Les propriétés (hypothesis)

`tests/test_proprietes.py`, 17 propriétés BORNÉES (150 exemples, 40 pour celles qui créent des fichiers ; ~4 s pour
le fichier) :

- **Versions** : réflexive, antisymétrique, transitive, même ordre que les nombres (zéros de fin ignorés),
  `update_disponible` ⇔ « strictement plus récente », rien installé → rien à mettre à jour.
- **Tri des Proton** : `GE-Proton9-27` avant `GE-Proton10-1`, le plus récent GE choisi ; la clé de tri se compare
  toujours (c'est cette propriété qui a trouvé **B8**).
- **Chemins hôte ↔ Wine** : dans `drive_c` → `C:\…` exact ; ailleurs → `Z:\…` et retour au chemin de départ.
- **INI** : `lecture_ini` relu puis réécrit = le fichier à l'octet ; ce que `_poser` pose, `_valeur` le relit ; poser
  deux fois ne change plus rien ; commenter une clé la fait disparaître ; idem pour `dgVoodoo.conf`.
- **Compteur de morts** : il compte exactement ce que la DLL écrit et ignore le reste, classement trié.

Une propriété n'est jamais marquée `xfail` (hypothesis ne retrouve pas forcément l'exemple à chaque passe : un
`xfail(strict=True)` y deviendrait instable) : le bug qu'elle a trouvé (B8) est prouvé par un test DÉTERMINISTE.

---

## 6. Les correctifs proposés (non appliqués, mais essayés)

Appliqués dans une copie jetable du dépôt : **les 15 tests `xfail` passent (XPASS)**, ruff et mypy restent propres,
et la suite existante reste verte (5068 réussis, 48 sautés ; les 15 seuls échecs sont les 15 XPASS stricts attendus). Diff complet (226 lignes) livré avec ce rapport
(`correctifs-proposes.diff`) ; l'essentiel :

**B1 et B8** — chiffres ASCII seulement :

```diff
--- a/src/core/version_utils.py
-        return [int(x) if x.isdigit() else 0 for x in v.lstrip("v").split(".")]
+        return [int(x) if x.isascii() and x.isdigit() and len(x) <= 18 else 0
+                for x in v.lstrip("v").split(".")]
--- a/src/core/compat.py
-    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", nom)]
+    return [int(t) if i % 2 else t.lower() for i, t in enumerate(re.split(r"([0-9]+)", nom))]
```

**B9** — ne déballer que de vrais triplets (`folio_hp3.py`) :

```diff
-    for nom, _, valeur in props or ():
-        sortie.setdefault(nom, valeur)
+    for prop in _proprietes(props):
+        sortie.setdefault(prop[0], prop[2])
 …
+def _proprietes(props: object) -> list[textures_ue1.ProprieteLue]:
+    if not isinstance(props, list):
+        return []
+    return [p for p in props if isinstance(p, tuple) and len(p) == 3 and isinstance(p[0], str)]
```

(et `_niveaux`, `trouves = …` passent par `_proprietes`).

**B2** — toutes les erreurs de décompression (`partage_sauvegardes.py:244`) :

```diff
-    except (OSError, ValueError, zipfile.BadZipFile, UnicodeDecodeError, RuntimeError):
+    except (OSError, ValueError, zipfile.BadZipFile, UnicodeDecodeError, RuntimeError,
+            EOFError, zlib.error, lzma.LZMAError, zstd.ZstdError):
```

**B3 et B7** — `i18n._read_pack` :

```diff
-    except (OSError, ValueError) as exc:
+    except (OSError, ValueError, RecursionError) as exc:
 …
-    clean = {k: v for k, v in strings.items() if isinstance(k, str) and isinstance(v, str)}
+    clean = {k: v for k, v in strings.items() if isinstance(k, str) and isinstance(v, str)
+             and _gabarits(k) == _gabarits(v)}
+# _gabarits : les champs `{…}` d'un texte (string.Formatter().parse), None s'il est mal formé
```

**B4 et B6** — `pre_launch.ecrire_cle_ini` / `lire_cle_ini` :

```diff
-    if any(c in s for s in (patch.section, patch.key, value) for c in "\r\n"):
+    if any(len(f"x{s}x".splitlines()) > 1 for s in (patch.section, patch.key, value)):
 …
-                if eq_pos > 0 and stripped[:eq_pos].rstrip() == patch.key:
-                    lines[i] = f"{patch.key}={value}\n"
+                if eq_pos > 0 and stripped[:eq_pos].strip() == patch.key.strip():
+                    lines[i] = f"{patch.key.strip()}={value}\n"
```

(même comparaison dans `lire_cle_ini`, même `strip()` pour la ligne ajoutée). À compléter, côté catalogue, par un
refus des clés et sections hors de `^[A-Za-z0-9_.]+$` (non fait : hors du périmètre essayé).

**B5** — `reglages_conserves.fusionner` découpe comme `valeurs`, fins de ligne gardées une par une :

```diff
-    fin = "\r\n" if "\r\n" in neuf else "\n"
-    lignes = neuf.split(fin)
+    lignes = neuf.splitlines(keepends=True)
     …
-    for i, ligne in enumerate(lignes):
+    for i, brute in enumerate(lignes):
+        ligne = brute.splitlines()[0] if brute.splitlines() else ""
+        fin = brute[len(ligne):]
     …
-            lignes[i] = ancienne
+            lignes[i] = ancienne + fin
-    return fin.join(lignes), changees
+    return "".join(lignes), changees
```

Une fois un correctif appliqué : son test `xfail` passe en XPASS, `strict` le fait échouer → retirer le marqueur, et
la ligne correspondante de `CONNUS` dans `tests/fuzz/_commun.py`.

---

## 7. Ce qu'il reste à faire

1. **Appliquer B1** au plus tôt (une ligne), puis les autres correctifs du § 6.
2. **Ajouter `hypothesis`** à `.github/requirements/tests.in` et regénérer `tests.txt` : sans lui,
   `tests/test_proprietes.py` est sauté en CI (un seul « s » de plus, 17 propriétés perdues).
3. **Ajouter les cinq nouvelles cibles** à la matrice de `fuzz.yml` (`sauvegardes`, `paquet`, `ini`, `langue`, `maj`),
   avec `python tests/fuzz/amorces.py corpus` comme étape d'amorce, chemin `tests/fuzz/fuzz_<cible>.py`.
4. **Regarder le test qui dépend de l'ordre** (`test_manette_nav…test_un_rail_exclusif…`, § 2).
5. **Relancer les mutations** après chaque grosse modification d'un module à risque :
   `python -m pytest -p no:xdist -o addopts= --cov=src/core --cov-context=test --cov-report=` avec
   `COVERAGE_CORE=ctrace`, puis `python tests/fuzz/mutants.py --couverture .coverage --travail /tmp/mutants -j 4 <module>`.

---

## 8. Suite donnée (2026-11-29, fusion dans `main`)

**Les neuf bugs sont corrigés**, et leurs tests `TestBug…` sont devenus des tests de non-régression (plus aucun
`xfail`, `CONNUS` vide : le fuzzer les surveille de nouveau).

- **B1** était à moitié corrigé dans `main` (chiffres ASCII, 2026-11-16) ; la version de 5000 chiffres levait
  encore : `version_utils._CHIFFRES` prend au plus 18 chiffres.
- **B2** et **B3** : `partage_sauvegardes._ILLISIBLE` réunit toutes les erreurs de lecture d'un paquet (deflate,
  lzma, Zstandard si `compression.zstd` existe, `RecursionError` du manifeste). Sous Python 3.15, `json` lève
  désormais `RecursionError` (« Stack overflow ») sur un fichier de langue très imbriqué : B3 n'était plus
  théorique.
- **B4** et **B6** : `pre_launch._meme_nom` compare sans les espaces autour, et le refus des sauts de ligne vaut
  pour tous ceux que `splitlines` connaît.
- **B5**, **B7**, **B8**, **B9** : comme au § 6. Pour B7, le filtre garde les 1894 entrées livrées de `en.json` et
  les 1895 de `es.json`.
- **L'entrée de B9** (741 octets) n'avait pas été gardée : `corpus/` est ignoré par git. Le test fabrique désormais
  les propriétés lues, sans fichier.
- **Trois tests de mutation** visaient un `main` plus ancien : `du_onglet` retiré (code mort, 2026-11-19), la version
  par défaut prise par numéro et non plus par position, et « = » qui ne fait plus un trait horizontal (2026-11-22).
- **§ 7** : `hypothesis` est déclaré (`pyproject.toml`, `requirements-dev.txt`, `tests.txt`), et les cinq cibles
  de `tests/fuzz/` sont dans la matrice de `fuzz.yml`, amorcées par `amorces.py` (PyQt6 ajouté à `fuzz.txt` :
  `updater` en dépend). Les propriétés des chemins Wine sont réservées à Linux.
- **Fermé le 2026-12-02** : le test qui dépendait de l'ordre (§ 2) supposait l'ABSENCE du filtre de focus
  (`focus_visible`), que `main.py` pose au démarrage et qu'un test de `test_focus_visible.py` laissait posé pour la
  suite du processus ; il le pose désormais lui-même et attend le vrai comportement (↑ depuis la page rentre dans le
  rail par la rubrique cochée). `fuzz/` est réuni dans `tests/fuzz/` : neuf cibles, un dossier, `fuzz.yml` sans
  colonne `dossier`.
