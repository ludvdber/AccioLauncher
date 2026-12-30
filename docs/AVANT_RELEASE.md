# Avant une release : l'essai en jeu

Les tests automatiques ne lancent aucun vrai jeu. Cet essai, si : il joue chaque jeu **depuis la vraie fenêtre du launcher** (bouton JOUER), puis rend un verdict point par point. À faire avant toute release qui touche au lancement, à la surveillance du processus (`process_monitor.py`, `game_session.py`), au catalogue ou aux DLL du correctif. Pas pour une release qui ne change que des textes.

## Ce qu'il faut

- **Le feu vert de Ludo, donné pour cet essai.** L'essai prend la souris et le clavier : le PC doit être libre pendant environ 15 minutes pour HP1 à HP6, plus Quidditch. Le pilote refuse de partir sans `ACCIO_OUI=1` et sans le feu vert non échu de la file d'essais (Ludo, 2026-11-16 : « les essais doivent partir uniquement si je dis oui spécifiquement »).
- **HP7 et HP8 seulement si Ludo les demande**, par la file d'essais et au feu vert comme les autres, en dernier (HP8 s'est figé sur tous les cœurs le 2026-09-25). Le pilote les sait depuis le 2026-10-09 (`hp7a`, `hp7b` : démarrage, image qui bouge, processeur sous 50 %, Alt+Tab, fermeture) ; ce jour-là, à sa demande, 10/10 chacun, aucun figeage.
- **Une étiquette par jeu** (`v1.2.0-hp2`…) : les preuves d'une même étiquette s'écrasent d'un jeu à l'autre.
- Le son du jeu est coupé tout seul (`son.py`). Après un plantage du pilote : `py -3.15 son.py retablir`, jeu relancé.
- **Lancer le pilote tel quel, jamais sous le `timeout` de Git Bash** (2026-10-14) : le processus mourait (code 127) dès que le launcher passait dans la zone de notification, le jeu restait ouvert et la remise en état n'avait pas lieu, sur les six jeux. Depuis PowerShell, sans enveloppe, tout passe. Le filet de 12 minutes est déjà dans le pilote.

## Les lancements

Le pilote vit dans l'atelier, hors dépôt : `C:\Users\User\Tools\accio_fix_atelier\essai_avant_release.py`. L'essai part d'une demande déposée dans `file_essais\a_faire\` de l'atelier (modèle : `file_essais\faits\29_principal_avant_release_135\demande.sh` ; mode d'emploi : `file_essais\LISEZMOI.md`), qui ne s'exécute qu'au feu vert de Ludo. Elle appelle, un lancement par jeu, avec `ACCIO_OUI=1` :

```text
py -3.15 essai_avant_release.py hp1 v1.4.0-hp1
py -3.15 essai_avant_release.py hp2 v1.4.0-hp2
... jusqu'à hp6, puis qwc
```

D'abord un passage à blanc, sans « oui », jeu par jeu : `set ACCIO_A_BLANC=1` (PowerShell : `$env:ACCIO_A_BLANC='1'`) puis `py -3.15 essai_avant_release.py hp4 a_blanc_v1.4.0-hp4`. Le vrai clic JOUER part, mais le jeu est remplacé par un `ping` invisible et le launcher reste hors écran. 6/6 attendu pour chaque jeu ; un échec vient alors du pilote ou du launcher, pas du jeu. Aucun jeu ne doit tourner (le pilote refuse sinon). Le passage à blanc ne lit que le launcher : il se refait sur l'arbre qui sera publié (après une fusion de branche).

| Jeu | Ce que le pilote fait | Ce qui est vérifié |
|---|---|---|
| HP1 | attend le menu, Alt+Entrée ×2, Alt+Tab | fenêtre en moins de 60 s, le jeu survit à Alt+Tab, grâce de relance gardée |
| HP2 | reprise directe (`-LOADGAME=0 -SAVESLOT=K`, réglage « Reprendre ouvre la dernière partie ») ; sans elle, boîte de démarrage, « Charger partie », emplacement 1 ; puis Alt+Entrée ×2, Alt+Tab | idem, et la relance de l'assistant ne ferme pas la session |
| HP3 | menu pendant 45 s, Alt+Tab | fenêtre, survie à Alt+Tab, retour sans attendre 10 s |
| HP4, HP5, HP6 | menus scriptés, F8 (avant/après du correctif), banc F11 de 30 s, Alt+Tab | fenêtre, survie à Alt+Tab, retour sans attendre 10 s |
| Quidditch (`qwc`) | menu, Alt+Tab | fenêtre, survie à Alt+Tab, retour sans attendre 10 s |

Pour tous : fermeture propre (WM_CLOSE, sans tuer le jeu), le launcher revient à l'écran, la barre du bas dit « partie terminée », aucune écriture de registre demandée. Le pilote remet ensuite à l'octet ce qu'il a touché (dossier du jeu, `_Launcher`, Documents de HP1 à HP3) et garde les sauvegardes avant/après.

## Lire le résultat

Les preuves sont dans `captures\release\<étiquette>\` de l'atelier (journaux et copies de travail ignorés par git) : `journal.txt` (dernière ligne : `VERDICT HPx : n/m points`), captures, `launcher.log`, bancs F11. Le code de sortie est 1 s'il y a un échec. **Un seul ÉCHEC bloque la release** tant qu'il n'est pas expliqué.

Le point « n'attendent plus 10 s » mesure ACT-049 : HP3 à HP6 doivent rendre la main en moins de 6 s, HP1 et HP2 garder leur grâce d'au moins 8 s (`relance` au catalogue). Depuis la reprise directe (2026-10-24), HP1 à HP3 s'ouvrent sur la dernière partie, sans menu : un seul processus au départ, et la grâce reste pour une partie chargée depuis le jeu. Pour HP2, la grâce sert au CHARGEMENT de la partie (le processus de départ meurt, le jeu relancé prend sa place) : le point passe si la session a survécu à cette relance avec une seule fin, et la fermeture est ensuite vue tout de suite (0,8 s, normal).

**Points déjà connus, non bloquants** (phase 6 de l'audit, revus le 2026-10-09) : HP3 n'a plus de fenêtre après l'Alt+Tab du pilote (il est minimisé, et le pilote n'a pas le premier plan pour le remettre ; un second Alt+Tab de joueur le rend) ; Quidditch de même. `ACCIO_RETOUR_ALTTAB=1` fait faire ce second Alt+Tab au pilote et lève ce faux échec. Depuis le correctif 2.4.0 (archive HP3 1.7), il se ferme sur `WM_CLOSE` (1,3 s, vu le 2026-11-05) ; une DLL plus ancienne l'ignore encore (tué après 25 s).

**F12 échoue parfois, au hasard** (relevé sur tous les essais du 22 au 25 octobre : HP6 le 22, HP3 le 24 puis réussi au second passage, HP1 le 25 à 00 h 16 puis 9/9 à 00 h 19, sans changement de code). Cause : Windows refuse parfois le premier plan au jeu ; depuis le 2026-11-08, le pilote le vérifie à part (point « F12 : jeu au premier plan pour le recevoir », seul échec de HP5 le 2026-11-16, 7/8) ; les captures de Ludo prouvent que F12 marche en jeu. Un ÉCHEC F12 seul se rejoue une fois avant de bloquer la release.
