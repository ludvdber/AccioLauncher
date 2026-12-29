"""Tests pour src/core/i18n.py — intégrité et couverture des fichiers de langue.

Les traductions vivent désormais dans `src/data/i18n/<code>.json` (contribuables
sans toucher au Python). Le test central est celui de COUVERTURE : il extrait par
AST tous les `tr("…")` du code et exige une entrée dans chaque langue — c'est ce
qui empêche une chaîne d'apparaître en français au milieu d'une UI anglaise.
"""

import ast
import glob
import json
from pathlib import Path

import pytest

import src.core.i18n as i18n
from src.core.config import I18N_DIR
from src.core.i18n import (
    SOURCE_LANGUAGE, available_languages, detect_system_language, is_supported,
    set_language, tr, translator_credits,
)

# Chaînes réellement identiques dans plusieurs langues (marques, gabarits nus).
IDENTIQUES_TOLEREES = {
    "Combos",
    # « Halloween » s'écrit pareil dans les trois langues (la citrouille qui
    # accompagnait la clé a été retirée : U+1F383 sortait en emoji couleur).
    "Discord", "Version {}", "Catalogue {}", "Catalogue", "Menus", "Versions de {}", "Versions", "Halloween",
    "Accio Launcher {}", "Folio", "Folio de {}", "Badges", "Collections",
    "Quidditch", "Gryffindor", "Slytherin", "Ravenclaw", "Hufflepuff",
    # Ce que la course montre dans le jeu (page Course) : « Simple » en anglais comme en espagnol.
    "Simple",
    # « Gris » (vert des montagnes) s'écrit pareil en espagnol.
    "Gris",
    # Les mots techniques des fiches de la page Image (refonte B) : des sigles.
    "FXAA", "MSAA",
    # Les noms des aperçus avant/après de la page Image (1.5) : la marque et des sigles.
    "Accio", "MSAA ×4", "Pack HD", "×1,5",
    # Le preset le plus dur (Ludo, 2026-11-20) : la formule du livre, la même dans toutes les éditions.
    "Avada Kedavra",
    # Couleurs du ciel de HP6 qui s'écrivent pareil en anglais.
    "Orange", "Mauve", "Turquoise",
    # Difficulté du Quidditch de HP1/HP2 : « Expert » s'écrit pareil en anglais.
    "Expert",
    # « restantes » s'écrit pareil en français et en espagnol.
    "~{} s restantes", "~{} min restantes", "~{} h restantes", "~{h} h {m} restantes",
    # « En 2026 », « En septembre » : la préposition est la même en espagnol.
    "En {}",
    # Le nom du menu de Sécurité Windows en anglais (aide antivirus).
    "Exclusions",
    # « Contraste » : même mot en espagnol (réglage d'image du correctif).
    "Contraste",
    # « Vignette » (coins assombris, réglage d'image du correctif) : même mot en anglais.
    "Vignette",
    # « Textures » : même mot en anglais (famille d'effets de « Qualité d'image »).
    "Textures",
    # Éditeur de touches de HP4 : « Pause » en anglais, « Fin » (la touche) en espagnol.
    "Pause", "Fin",
    # Le surtitre de l'annonce des nouveautés : même mot en anglais.
    "Important",
    # Presets de difficulté de la 1.4 : mêmes mots en anglais et en espagnol.
    "Normal", "Hardcore", "Implacables",
    # Carte de progression de la fiche : « Installation » en anglais, et « 42 % »
    # garde son espace en espagnol comme en français.
    "Installation", "{} %",
    # Noms de produits Microsoft : ils ne se traduisent pas.
    "Visual C++ x86", "Visual C++ 2005 x86", "Visual C++ 2008 x86", "Visual C++ 2010 x86",
    "DirectX 9 ({})", "DirectX ({})",
    # Abréviations d'unités de durée, identiques en FR/EN/ES. L'abréviation
    # n'est pas une paresse : elle évite l'accord du singulier (« 1 hour » vs
    # « 2 hours »), qu'une grille de statistiques rencontrerait à chaque ligne
    # et qu'un format à trous ne sait pas rendre.
    "{} h", "{} min", "{} h {} min",
    # « < 1 min » n'a rien a traduire : un signe mathematique et une
    # abreviation d'unite, identiques dans les trois langues. C'est la forme
    # courte de « moins d'une minute », reservee a la legende d'une jaquette
    # ou la place se compte en dizaines de pixels.
    "< 1 min",
    # « saga » vient de l'islandais et a fait le tour de l'Europe sans changer :
    # « La saga » s'ecrit a l'identique en francais et en espagnol.
    "La saga",
}

LANG_FILES = sorted(Path(p) for p in glob.glob(str(I18N_DIR / "*.json")))


def _tr_literals(path: str) -> list[str]:
    """Arguments littéraux de tous les appels `tr("…")` d'un fichier."""
    tree = ast.parse(Path(path).read_text(encoding="utf-8"))
    sortie = [
        node.args[0].value
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
        and node.func.id == "tr" and node.args
        and isinstance(node.args[0], ast.Constant)
        and isinstance(node.args[0].value, str)
    ]
    # `trn(n, un, plusieurs)` (2026-10-29) : ses DEUX gabarits sont des clés.
    sortie += [
        arg.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "trn"
        for arg in node.args[1:3]
        if isinstance(arg, ast.Constant) and isinstance(arg.value, str)
    ]
    return sortie


def _source_files() -> list[str]:
    """Tous les fichiers qui peuvent appeler `tr()`.

    **`main.py` en fait partie** et était absent de ce balayage : il portait
    alors les étapes de l'écran de démarrage — « Initialisation », « Prêt »… —,
    c'est-à-dire le tout premier texte que voit un utilisateur. Elles se
    trouvaient traduites (vérifié le 2026-08-28, aucune manquante), donc ce
    n'était pas un défaut vivant ; mais rien n'obligeait la suivante à l'être.
    Un filet qui laisse passer la première impression n'en est pas un.
    """
    return glob.glob("src/**/*.py", recursive=True) + ["main.py"]


def _source_keys() -> set[str]:
    keys: set[str] = set()
    for path in _source_files():
        keys |= set(_tr_literals(path))
    return keys


def _strings(path: Path) -> dict[str, str]:
    return json.loads(path.read_text(encoding="utf-8"))["strings"]


class TestFichiersDeLangue:
    def test_au_moins_deux_langues(self):
        assert len(LANG_FILES) >= 2, "en.json et es.json au minimum"

    @pytest.mark.parametrize("path", LANG_FILES, ids=lambda p: p.stem)
    def test_structure(self, path):
        raw = json.loads(path.read_text(encoding="utf-8"))
        assert isinstance(raw.get("_meta"), dict)
        assert raw["_meta"].get("code") == path.stem
        assert raw["_meta"].get("name")
        assert isinstance(raw["_meta"].get("translators"), list)
        assert isinstance(raw.get("strings"), dict)

    @pytest.mark.parametrize("path", LANG_FILES, ids=lambda p: p.stem)
    def test_pas_de_cle_dupliquee(self, path):
        """`json.load` garde SILENCIEUSEMENT la dernière valeur d'une clé répétée.

        Un doublon écraserait donc une traduction sans le moindre signal — il
        faut relire les paires brutes pour le détecter.
        """
        seen: list[str] = []
        json.loads(path.read_text(encoding="utf-8"),
                   object_pairs_hook=lambda pairs: seen.extend(k for k, _ in pairs))
        doublons = {k for k in seen if seen.count(k) > 1}
        assert not doublons, f"Clés dupliquées dans {path.name} : {doublons}"

    @pytest.mark.parametrize("path", LANG_FILES, ids=lambda p: p.stem)
    def test_valeurs_non_vides(self, path):
        vides = [k for k, v in _strings(path).items() if not isinstance(v, str) or not v.strip()]
        assert not vides, f"Traductions vides dans {path.name} : {vides[:5]}"

    @pytest.mark.parametrize("path", LANG_FILES, ids=lambda p: p.stem)
    def test_placeholders_preserves(self, path):
        """Un `{}` perdu à la traduction fait planter le `.format()` appelant."""
        faux = [
            k for k, v in _strings(path).items()
            if k.count("{}") != v.count("{}") or k.count("%p%") != v.count("%p%")
        ]
        assert not faux, f"Placeholders incohérents dans {path.name} : {faux[:5]}"

    @pytest.mark.parametrize("path", LANG_FILES, ids=lambda p: p.stem)
    def test_pas_de_traduction_identique(self, path):
        identiques = {k for k, v in _strings(path).items() if k == v}
        assert identiques <= IDENTIQUES_TOLEREES, (
            f"Traductions identiques à la clé dans {path.name} : "
            f"{identiques - IDENTIQUES_TOLEREES}")


class TestCouverture:
    def test_toutes_les_chaines_du_code_sont_traduites(self):
        """Chaque `tr("…")` du code doit exister dans CHAQUE langue.

        Sans ce test, ajouter un widget sans compléter les fichiers de langue
        laisse une chaîne française au milieu d'une UI anglaise ou espagnole.
        """
        keys = _source_keys()
        assert len(keys) > 150, "extraction AST anormalement pauvre"
        for path in LANG_FILES:
            manquants = keys - set(_strings(path))
            assert not manquants, (
                f"{len(manquants)} chaîne(s) sans traduction dans {path.name} : "
                f"{sorted(manquants)[:5]}")


class TestPasDeClesOrphelines:
    """Aucune clé de traduction ne doit survivre au texte qu'elle traduisait.

    **34 clés mortes s'étaient accumulées** (audit du 2026-08-28) : l'ancien
    tableau de bord des statistiques, le réglage « vérifier au démarrage »
    supprimé, et une dizaine de formulations remplacées. Rien ne les voyait —
    `TestCouverture` vérifie le sens INVERSE (toute chaîne du code est
    traduite), et ce sens-là ne dit jamais qu'une clé ne sert plus.

    Le coût n'est pas le poids du fichier : c'est qu'un traducteur bénévole
    traduit ces lignes-là aussi. Lui faire dépenser son temps sur des chaînes
    que personne ne verra est la meilleure façon de ne pas en recevoir une
    seconde contribution.

    La clé doit apparaître comme LITTÉRAL quelque part dans `src/`, pas
    forcément dans un `tr()` : certaines sont résolues dynamiquement — les noms
    de maison (`tr(palette.nom)`) et les formes singulier/pluriel du compteur
    de téléchargements. Chercher dans le TEXTE des sources ne marcherait pas :
    les commentaires citent « Serpentard » ou « Gryffondor » sans les employer.
    """

    @staticmethod
    def _litteraux_du_code() -> set:
        litteraux = set()
        for chemin in _source_files():
            arbre = ast.parse(Path(chemin).read_text(encoding="utf-8"))
            for n in ast.walk(arbre):
                if isinstance(n, ast.Constant) and isinstance(n.value, str):
                    litteraux.add(n.value)
        return litteraux

    def test_chaque_cle_correspond_a_une_chaine_du_code(self):
        litteraux = self._litteraux_du_code()
        assert len(litteraux) > 200, "extraction AST anormalement pauvre"
        for path in LANG_FILES:
            orphelines = sorted(set(_strings(path)) - litteraux)
            assert not orphelines, (
                f"{len(orphelines)} clé(s) orpheline(s) dans {path.name} — "
                f"le texte qu'elles traduisaient n'existe plus : "
                f"{orphelines[:5]}")

    def test_les_cles_resolues_dynamiquement_survivent(self):
        """Contre-épreuve du test précédent : il ne doit pas se contenter des
        `tr()` littéraux, sinon il exigerait la suppression de clés VIVANTES."""
        litteraux = self._litteraux_du_code()
        for cle in ("Gryffondor", "Serpentard", "Poudlard (or)",
                    "{} téléchargement", "{} téléchargements"):
            assert cle in litteraux, f"{cle!r} est pourtant utilisée"


class TestTr:
    def test_francais_est_la_source(self):
        set_language(SOURCE_LANGUAGE)
        assert tr("N'importe quoi d'inconnu") == "N'importe quoi d'inconnu"

    def test_anglais(self):
        set_language("en")
        try:
            assert tr("Fermer") == "Close"
        finally:
            set_language(SOURCE_LANGUAGE)

    def test_espagnol(self):
        set_language("es")
        try:
            assert tr("Fermer") == "Cerrar"
        finally:
            set_language(SOURCE_LANGUAGE)

    def test_cle_absente_ne_leve_jamais(self):
        set_language("es")
        try:
            assert tr("Clé totalement inconnue") == "Clé totalement inconnue"
        finally:
            set_language(SOURCE_LANGUAGE)

    def test_langue_inconnue_retombe_sur_la_source(self):
        set_language("kl")
        try:
            assert tr("Fermer") == "Fermer"
        finally:
            set_language(SOURCE_LANGUAGE)


class TestDecouverte:
    def test_le_francais_est_en_tete(self):
        langues = available_languages()
        assert langues[0].code == SOURCE_LANGUAGE

    def test_en_et_es_sont_proposes(self):
        codes = {info.code for info in available_languages()}
        assert {"fr", "en", "es"} <= codes

    def test_is_supported(self):
        assert is_supported("es")
        assert not is_supported("kl")

    def test_credits_excluent_la_source(self):
        noms = {nom for nom, _ in translator_credits()}
        assert "Français" not in noms
        assert noms, "au moins une langue traduite doit créditer quelqu'un"

    def test_detection_systeme_retourne_une_langue_supportee(self):
        assert is_supported(detect_system_language())

    @pytest.mark.parametrize(("env", "attendu"), [
        # Ubuntu : `LANGUAGE` est la liste de préférences, `LANG` reste en anglais.
        ({"LANG": "en_US.UTF-8", "LANGUAGE": "fr:en"}, "fr"),
        # « C » ne dit aucune langue : on passe à la suivante.
        ({"LC_ALL": "C.UTF-8", "LANG": "es_ES.UTF-8"}, "es"),
        # Une langue non proposée ne coupe pas la liste.
        ({"LANGUAGE": "kl:fr"}, "fr"),
    ])
    def test_l_ordre_de_gettext_sous_linux(self, monkeypatch, env, attendu):
        """Audit du 2026-11-16 : `LANGUAGE` lu en dernier, `LC_ALL=C` qui arrêtait tout."""
        import src.core.i18n as i18n
        monkeypatch.setattr(i18n.sys, "platform", "linux")
        for var in ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG"):
            monkeypatch.delenv(var, raising=False)
        for var, valeur in env.items():
            monkeypatch.setenv(var, valeur)
        assert detect_system_language() == attendu

    def test_la_langue_de_windows_sans_liste_codee(self):
        """Une liste {en, es, fr} ne pré-choisissait jamais un 4e paquet (règle 54)."""
        from src.core.i18n import langue_windows
        assert langue_windows(0x040C) == "fr" and langue_windows(0x0C0A) == "es"
        assert langue_windows(0x0407) == "de" and langue_windows(0x0816) == "pt"
        assert langue_windows(0x7FFF) == ""


class TestSurchargeUtilisateur:
    """Fichier déposé dans ~/Games/AccioLauncher/i18n/ — workflow du traducteur.

    C'est ce qui permet à un contributeur de voir sa traduction dans le vrai
    launcher sans attendre une release. Si ce mécanisme casse, le guide de
    docs/TRANSLATORS.md ment.
    """

    @pytest.fixture
    def user_dir(self, tmp_path, monkeypatch):
        monkeypatch.setattr(i18n, "USER_I18N_DIR", tmp_path)
        i18n._reset_for_tests()
        yield tmp_path
        i18n._reset_for_tests()
        set_language(SOURCE_LANGUAGE)

    @staticmethod
    def _write(path: Path, code: str, name: str, strings: dict, translators=("Moi",)):
        (path / f"{code}.json").write_text(
            json.dumps({"_meta": {"code": code, "name": name,
                                  "translators": list(translators)},
                        "strings": strings}, ensure_ascii=False),
            encoding="utf-8")

    def test_nouvelle_langue_decouverte(self, user_dir):
        self._write(user_dir, "de", "Deutsch", {"Fermer": "Schließen"})
        assert is_supported("de")
        set_language("de")
        assert tr("Fermer") == "Schließen"

    def test_surcharge_partielle_complete_lembarque(self, user_dir):
        """Surcharger une chaîne ne doit pas faire perdre les 210 autres."""
        self._write(user_dir, "es", "Español", {"Fermer": "CERRAR (test)"})
        set_language("es")
        assert tr("Fermer") == "CERRAR (test)"
        assert tr("Annuler") == "Cancelar", "le reste de l'espagnol embarqué survit"

    def test_fichier_illisible_est_ignore(self, user_dir):
        """Un JSON cassé ne doit jamais empêcher le launcher de démarrer."""
        (user_dir / "it.json").write_text("{ pas du json", encoding="utf-8")
        assert not is_supported("it")
        set_language("es")
        assert tr("Fermer") == "Cerrar"

    def test_valeurs_non_texte_ignorees(self, user_dir):
        self._write(user_dir, "pt", "Português", {"Fermer": 42, "Annuler": "Cancelar"})
        set_language("pt")
        assert tr("Fermer") == "Close", "valeur aberrante -> repli anglais"
        assert tr("Annuler") == "Cancelar"

    def test_traducteur_credite(self, user_dir):
        self._write(user_dir, "de", "Deutsch", {"Fermer": "Schließen"},
                    translators=("Ada",))
        credits = dict(translator_credits())
        assert "Ada" in credits.get("Deutsch", ())


class TestAucunTexteVisibleHorsTr:
    """M-08 / ACT-005 : `TestCouverture` ne voit que ce qui passe par `tr()`.
    Un texte écrit en dur dans un `setText` ou un `setAccessibleName` lui
    échappe par construction — neuf l'avaient fait (audit du 2026-10-07),
    dont cinq noms qu'un lecteur d'écran lisait en français à tout le monde.

    Le balayage cherche les littéraux d'au moins un mot passés DIRECTEMENT à un
    appel d'affichage. Ce qui doit rester en dur est listé ci-dessous, avec sa
    raison : une exception s'ajoute en connaissance de cause, jamais pour faire
    passer le test."""

    APPELS = {
        "setText", "setWindowTitle", "setToolTip", "showMessage", "setPlaceholderText",
        "QLabel", "QPushButton", "QCheckBox", "QRadioButton", "QGroupBox", "addItem",
        "show_message", "addAction", "setStatusTip", "emit", "critical", "warning",
        "information", "question", "setInformativeText", "setAccessibleName",
        "setAccessibleDescription", "addButton",
    }
    # Noms propres, qui ne se traduisent pas.
    NOMS = {"Discord", "Ko-fi", "Accio Launcher", "GitHub"}
    # (fichier, début du texte) → raison.
    EXCEPTIONS = {
        ("settings_panel.py", "Accio Launcher "): "la marque et son numéro",
        ("onboarding.py", "Langue · Language · Idioma"):
            "trilingue exprès : la langue n'est pas encore choisie",
        ("installer.py", "Erreur d'installation :"):
            "va au journal ; la boîte dit la cause traduite (ACT-003)",
        ("installer.py", "Format d'archive non supporté :"):
            "va au journal ; la boîte dit la cause traduite (ACT-003)",
    }

    @staticmethod
    def _nom(appel: ast.Call) -> str:
        f = appel.func
        return f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")

    @classmethod
    def _textes(cls, noeud):
        if isinstance(noeud, ast.Constant) and isinstance(noeud.value, str):
            yield noeud.value
        elif isinstance(noeud, ast.JoinedStr):
            yield "".join(v.value for v in noeud.values if isinstance(v, ast.Constant))
        elif isinstance(noeud, ast.BinOp):
            yield from cls._textes(noeud.left)
            yield from cls._textes(noeud.right)
        elif isinstance(noeud, ast.IfExp):
            yield from cls._textes(noeud.body)
            yield from cls._textes(noeud.orelse)

    def _fautes(self) -> list[str]:
        import re
        mot = re.compile(r"[A-Za-zÀ-ÿ]{3,}")
        fautes = []
        for chemin in _source_files():
            nom_fichier = Path(chemin).name
            arbre = ast.parse(Path(chemin).read_text(encoding="utf-8"))
            for n in ast.walk(arbre):
                if not isinstance(n, ast.Call) or self._nom(n) not in self.APPELS:
                    continue
                # Le journal n'est pas affiché.
                if isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name) \
                        and n.func.value.id in ("log", "logging", "logger", "root"):
                    continue
                for arg in n.args:
                    for texte in self._textes(arg):
                        t = texte.strip()
                        if not mot.search(t) or t in self.NOMS:
                            continue
                        if t.startswith("<") or re.fullmatch(r"[a-z_][a-z0-9_]*", t):
                            continue      # balisage, identifiant d'objet
                        if any(nom_fichier == f and t.startswith(debut)
                               for f, debut in self.EXCEPTIONS):
                            continue
                        fautes.append(f"{nom_fichier}:{n.lineno} {self._nom(n)}({t[:60]!r})")
        return fautes

    def test_aucun_texte_visible_hors_tr(self):
        fautes = self._fautes()
        assert not fautes, "Texte visible écrit en dur, à passer par tr() :\n" + "\n".join(fautes)

    def test_le_balayage_voit_encore_quelque_chose(self):
        """Sans cette garde, un balayage cassé passerait à vide en restant vert."""
        assert len(_source_files()) > 50
        assert self._nom(ast.parse('w.setText("x")').body[0].value) == "setText"
        assert list(self._textes(ast.parse('"a" if c else "Texte visible"').body[0].value)) \
            == ["a", "Texte visible"]


class TestLesTextesDesCartesDePrereglage:
    """Audit du 2026-10-29 : le texte d'une carte passait par `tr(texte)` sur une
    variable, angle mort de `TestCouverture`, et restait en français ailleurs."""

    def test_chaque_carte_est_traduite_partout(self):
        import json
        from pathlib import Path
        from src.core.reglages_table import PREREGLAGES
        cles = [c for _i, nom, texte, _v in PREREGLAGES for c in (nom, texte)]
        for fichier in Path("src/data/i18n").glob("*.json"):
            if fichier.stem == "fr":
                continue
            chaines = json.loads(fichier.read_text(encoding="utf-8"))["strings"]
            assert [c for c in cles if c not in chaines] == [], fichier.name


class TestCeQueLesTextesNeDisentPlus:
    """Décision de Ludo du 2026-10-29 (audit) : plus aucun tiret cadratin dans
    un texte visible, et plus d'« impossible » (ni « unable », « imposible ») :
    on dit ce qui se passe et quoi faire. Le catalogue (`games.json`) n'est pas
    balayé : il doit rester identique au dépôt des jeux, et se corrige là-bas."""

    _INTERDITS = ("—", "impossible", "imposible", "unable")

    def test_aucun_fichier_de_langue(self):
        fautifs = []
        for fichier in sorted(Path(I18N_DIR).glob("*.json")):
            chaines = json.loads(fichier.read_text(encoding="utf-8"))["strings"]
            for cle, valeur in chaines.items():
                for texte in (cle, valeur):
                    if any(m in texte.lower() for m in self._INTERDITS):
                        fautifs.append(f"{fichier.name}: {texte[:60]!r}")
        assert fautifs == []

    def test_aucun_texte_passe_a_tr_dans_le_code(self):
        fautifs = []
        for fichier in [*Path("src").rglob("*.py"), Path("main.py")]:
            for noeud in ast.walk(ast.parse(fichier.read_text(encoding="utf-8"))):
                if (isinstance(noeud, ast.Call) and getattr(noeud.func, "id", "") == "tr"
                        and noeud.args and isinstance(noeud.args[0], ast.Constant)
                        and isinstance(noeud.args[0].value, str)
                        and any(m in noeud.args[0].value.lower() for m in self._INTERDITS)):
                    fautifs.append(f"{fichier}:{noeud.lineno}")
        assert fautifs == []

    def test_les_donnees_embarquees_affichees(self):
        """Nouveautés, encyclopédie, atelier, discographie, cinématiques : du texte
        montré tel quel, en trois langues."""
        fautifs = []
        for nom in ("nouveautes", "encyclopedie", "atelier", "discographie", "cinematiques"):
            texte = Path(f"src/data/{nom}.json").read_text(encoding="utf-8")
            fautifs += [f"{nom}: {m}" for m in self._INTERDITS if m in texte.lower()]
        assert fautifs == []


def test_typographie_francaise():
    """Audit UI, 2026-11-13 : des lignes des fiches d'aide commençaient par « : » ou « » »,
    d'autres finissaient sur « « ». En français, ces espaces sont insécables."""
    from src.core.i18n import set_language, typo
    set_language("fr")
    texte = typo("Vsync : plus de déchirure ? Revenir à « Bleu » ; 50 % <span style=\"color:#fff\">x</span>")
    assert texte == ("Vsync\u00a0: plus de déchirure\u202f? Revenir à «\u00a0Bleu\u00a0»\u202f; 50\u00a0% "
                     "<span style=\"color:#fff\">x</span>")
    set_language("en")
    try:
        assert typo("a : b") == "a : b", "seulement en français"
    finally:
        set_language("fr")
