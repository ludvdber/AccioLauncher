"""La table des réglages du correctif : les choix proposés, la classe `Reglage`,
la table `REGLAGES` (ordre d'affichage) et les `PREREGLAGES`. Pure donnée ; la
lecture et l'écriture de l'ini restent dans `reglages_correctif`.
"""
from dataclasses import dataclass

# Choix proposés pour la limite d'images. 0 = aucune.
LIMITES_FPS = (0, 60, 100, 120, 144)
# Échantillons du MSAA. Le correctif descend de lui-même à ce que la carte sait
# faire ; 16 n'est pas proposé : peu de cartes le font, et l'écart avec 8 ne se
# voit pas.
ECHANTILLONS_MSAA = (0, 2, 4, 8)
# Filtrage anisotrope : 0 = éteint (textures floues de biais), 16 = livré.
FILTRAGES = (0, 2, 4, 8, 16)
# Vivacité et contraste de l'étalonnage : des crans nommés plutôt que des
# nombres, qui ne disent rien à qui ne connaît pas le correctif. Les valeurs
# livrées y sont toutes (HP4/HP6 0.30 et 0.20, HP5 0.60 et 0.30).
VIVACITES = ((0, "Aucune"), (0.15, "Légère"), (0.3, "Moyenne"), (0.45, "Forte"), (0.6, "Très forte"))
CONTRASTES = ((0, "D'origine"), (0.1, "Léger"), (0.2, "Moyen"), (0.3, "Fort"))
# Coins assombris par « Couleurs retravaillées » ([Accio.Graphics] Vignette ; livrée à 0 dans HP6 (Ludo, 2026-11-15, vue en jeu), 0.08 dans HP5,
# 0 dans HP4). Issue #30 : un joueur voulait la retirer et ne pouvait le faire qu'à la main dans l'ini.
VIGNETTES = ((0, "Aucune"), (0.03, "Légère"), (0.06, "Moyenne"), (0.1, "Forte"))
# Netteté après le FXAA (livrée à 0.40 partout) et netteté des textures au loin
# (TextureLODBias : négatif = plus net ; HP5 livré à -1.5).
NETTETES = ((0, "Aucune"), (0.2, "Légère"), (0.4, "Moyenne"), (0.6, "Forte"))
NETTETES_LOINTAINES = ((0, "D'origine"), (-0.5, "Un peu plus nettes"), (-1, "Plus nettes"),
                       (-1.5, "Très nettes"))
# Taille de l'image au démarrage, [Accio.Game] Width et Height. Le jeu livré
# démarre en 640×480 : c'est l'« éteint », écrit tel quel s'il est choisi.
RESOLUTIONS = (("640x480", ""), ("1280x720", "1280×720"), ("1600x900", "1600×900"),
               ("1920x1080", "1920×1080"), ("2560x1440", "2560×1440"), ("3840x2160", "3840×2160"))
# WindowStyle du correctif : 1 = sans bordure sur tout l'écran (recommandé).
MODES_FENETRE = ((1, "Plein écran sans bordure"), (2, "Fenêtre"), (3, "Fenêtre redimensionnable"),
                 (4, "Sans bordure, à la taille de l'image"))
# AspectRatio : 0 = format livré. Les rapports sont écrits tels que le correctif les lit.
FORMATS = (("0", ""), ("16:9", "16:9"), ("16:10", "16:10"), ("21:9", "21:9"), ("32:9", "32:9"))
# AspectRatio de HP4 et de Quidditch : « auto » suit la taille de l'image ; 4:3 rend la vue d'origine.
FORMATS_AUTO = (("auto", ""), ("4:3", "4:3"), *FORMATS[1:])
# RemovedSpells du correctif (HP6) : les noms qu'il connaît, séparés par des virgules.
SORTS_RETIRES = (
    ("", ""), ("protego", "Protego"), ("protego,expelliarmus", "Protego et Expelliarmus"),
    ("protego,expelliarmus,petrificus,levicorpus", "Stupéfix seul en duel"),
)

# SkyColor du correctif (RRGGBB, en minuscules : la lecture des choix textuels ignore
# la casse) : quelques teintes nommées ; la première est la
# valeur par défaut du correctif.
COULEURS_CIEL = (("5a9eef", ""), ("ff9a5a", "Orange"), ("f2c14e", "Doré"), ("b48ce6", "Mauve"),
                 ("e07a8f", "Rose"), ("7fd6c2", "Turquoise"), ("c9ced6", "Gris"))
# La ligne des images par seconde du panneau ([Accio.Overlay] Color, correctif 2.6.0) : l'or du launcher
# d'abord, celui que le correctif prend sans la clé. Des teintes claires : le texte a une ombre, pas de fond.
COULEURS_COMPTEUR = (("d6a72c", ""), ("f0f0f4", "Blanc"), ("7ee07e", "Vert"), ("6ec8ff", "Bleu"),
                     ("ffe14d", "Jaune"), ("ff9a5a", "Orange"), ("ff7ab8", "Rose"))
COULEURS_SOUS_TITRES = (("f7f3e6", ""), ("ffffff", "Blanc"), ("ffe07a", "Jaune"), ("a9d8ff", "Bleu clair"),
                        ("b9efc0", "Vert clair"), ("ffc48c", "Orange clair"), ("ffb8d8", "Rose clair"))
LANGUES_MENU = (
    ("auto", ""), ("en", "English"), ("fr", "Français"), ("es", "Español"), ("de", "Deutsch"),
    ("it", "Italiano"), ("nl", "Nederlands"), ("pt", "Português"), ("pt-br", "Português (Brasil)"),
    ("pl", "Polski"), ("ru", "Русский"), ("sv", "Svenska"), ("da", "Dansk"), ("fi", "Suomi"),
    ("no", "Norsk"), ("cs", "Čeština"), ("hu", "Magyar"),
)

# Le préréglage « déplacement à gauche du clavier + sorts à la souris ». Le correctif
# lit les touches par le nom IMPRIMÉ sur le clavier du joueur : les mêmes POSITIONS
# s'appellent ZQSD sur un AZERTY et WASD sur un QWERTY. D'où des codes de balayage
# (clavier US : W A S D, puis E et R), traduits en lettres selon la disposition active.
_POSITIONS = (("MoveUp", 0x11, "W"), ("MoveLeft", 0x1E, "A"), ("MoveDown", 0x1F, "S"),
              ("MoveRight", 0x20, "D"), ("Accio", 0x12, "E"), ("Extremos", 0x13, "R"))
_SOURIS = (("Charm", "MouseLeft"), ("Jinx", "MouseRight"))

# Le panneau de performances : tout ce que l'overlay sait afficher en plus du
# compteur d'images, réglé d'un seul geste (le détail reste dans l'ini).
_PANNEAU = ("ShowFrameTime", "ShowGraph", "ShowCPU", "ShowGPU", "ShowVRAM", "ShowRAM", "ShowLatency")
# La résolution : deux clés, un seul choix (« 1920x1080 »).
_RESOLUTION = ("Width", "Height")


# Une valeur proposée : texte (« 1280x720 »), entier (60) ou réel (1.15).
type ValeurChoix = str | int | float


@dataclass(frozen=True)
class Reglage:
    ident: str
    section: str
    cle: str          # vide pour un réglage composé (touches, panneau)
    libelle: str      # clé tr() ; passer par textes() pour l'afficher
    aide: str         # clé tr()
    defaut: bool = True   # interrupteur : ce que fait le correctif quand la clé manque
    # Réglage à CHOIX (liste déroulante) : les valeurs proposées, dans l'ordre.
    # La PREMIÈRE (0 d'ordinaire ; 1 pour un facteur) s'affiche `zero` (clé
    # tr()) et vaut aussi pour une clé absente ; les autres s'affichent avec
    # `format_choix`. Vide : un interrupteur.
    # Des choix TEXTUELS (une langue) portent leur libellé : `noms_choix`,
    # (valeur, libellé) ; le premier vaut pour une clé absente et s'affiche
    # `zero`.
    choix: tuple[ValeurChoix, ...] = ()
    zero: str = ""
    format_choix: str = "{}"
    noms_choix: tuple[tuple[str, str], ...] = ()
    # L'onglet de la fenêtre de réglages : quelqu'un qui cherche son clavier ne
    # doit pas traverser l'anticrénelage.
    onglet: str = "jeu"
    # Ce que le réglage demande à la machine, au plus fort de ses choix :
    # (ressource, niveau 1 à 3) — « GPU », « CPU », « RAM ». Affiché en repère,
    # pour diriger vers ce qui coûte avant qu'un PC modeste ne rame.
    cout: tuple[tuple[str, int], ...] = ()
    # Change-t-il VRAIMENT l'image ? Beaucoup d'effets sont discrets ; ceux-là se voient.
    se_voit: bool = False
    # Libellés de choix NUMÉRIQUES (clés tr()) : (valeur, libellé). Le premier
    # s'affiche quand même `zero`. Vide : `format_choix`.
    etiquettes: tuple[tuple[object, str], ...] = ()
    # Le nom d'un cran porte aussi son chiffre (« Moyenne (0,3) ») : une valeur
    # « réglée à la main » (0,35) se situe alors parmi les autres.
    chiffre: bool = False
    # Ce que le correctif fait VRAIMENT de ces clés :
    # `depend_de` : sans CE réglage allumé, celui-ci n'a aucun effet (grisé) ;
    # `exclut` : l'allumer éteint l'autre, dans l'ini comme à l'écran.
    depend_de: str = ""
    exclut: str = ""
    # Le parent n'agit pour celui-ci que sur CETTE valeur (« Heure du ciel » : « Ciel » sur
    # « Heure choisie »). None : allumé suffit. « Bleu » laissait l'heure active, sans effet.
    depend_de_valeur: ValeurChoix | None = None
    # Encore en essai (Ludo, 2026-10-25 : « proposer avec un BETA ») : une
    # étiquette « Bêta » à côté du nom, et la fiche du « ? » le dit.
    beta: bool = False
    # En essai dans CES jeux seulement (Ludo, 2026-11-20 : ombres douces et braises de HP6, pas vues en jeu ;
    # les mêmes réglages sont vus dans HP5 et HP4) : `reglages_correctif.reglages_du_jeu` les y rend en bêta.
    beta_pour: tuple[str, ...] = ()
    # Le mot technique (clé tr()), dans la fiche seulement : la ligne porte un nom simple, et
    # le connaisseur retrouve « FXAA » ou « suréchantillonnage » (refonte B, Ludo 2026-11-13).
    technique: str = ""
    # La version de la DLL du correctif qui lit cette clé, quand sa SECTION existait avant elle (« Écran du
    # jeu », `[Accio.Window] Monitor`, 2.5.0) : `reglages_correctif.portes_par` ne la montre pas sous une DLL
    # plus ancienne, qui l'ignorerait (séance d'essais du 2026-11-27 : archives 1.4.2 en 2.4.0, sans la clé).
    correctif_min: tuple[int, ...] = ()
    # Interrupteur à plusieurs clés : (clé, sa valeur allumée), posées avec `cle` ; éteint, elles valent 0.
    cles_liees: tuple[tuple[str, str], ...] = ()


# L'ordre est celui de l'affichage. L'aide est une description COMPLÈTE : elle
# ne s'affiche plus sous la ligne mais dans la fiche du « ? »,
# qui y ajoute d'elle-même le coût, « se voit » et les dépendances.
REGLAGES: dict[str, Reglage] = {r.ident: r for r in (
    # ── Affichage (onglet Image, au-dessus de la qualité) ──
    # Clés lues par le nouveau correctif (tools/make_ini.py du dépôt du
    # correctif), vues en jeu.
    Reglage("resolution", "Accio.Game", "",
            "Résolution",
            "La taille de l'image au démarrage du jeu, livré en 640×480. Choisissez celle de "
            "votre écran pour l'image la plus nette ; elle se change aussi dans les options "
            "du jeu.",
            choix=tuple(v for v, _ in RESOLUTIONS), zero="D'origine (640×480)",
            noms_choix=RESOLUTIONS, onglet="affichage"),
    Reglage("mode_fenetre", "Accio.Window", "WindowStyle",
            "Mode d'affichage",
            "Plein écran sans bordure : le jeu couvre tout l'écran, et Alt+Tab passe à une "
            "autre fenêtre sans le figer (recommandé). Fenêtre : une fenêtre ordinaire, "
            "redimensionnable ou non. Sans bordure à la taille de l'image : ni cadre ni "
            "étirement.",
            choix=tuple(v for v, _ in MODES_FENETRE), zero="Plein écran sans bordure",
            etiquettes=MODES_FENETRE, onglet="affichage"),
    # HP1 et HP2 (`winmm.ini`, `source/winmm/fill.h` du correctif, vu) : leur moteur ouvre une
    # fenêtre à cadre ; à la taille de l'écran, la DLL retire le cadre, sans changer le mode de l'écran (celui
    # qui plante HP1 sur Alt+Tab). Issue #39 : le choix plein écran / fenêtre.
    Reglage("plein_ecran", "Accio.Window", "FillScreen",
            "Plein écran sans bordure",
            "Allumé : à la taille de l'écran, le jeu le couvre entièrement, sans cadre ni barre des "
            "tâches, et Alt+Tab reste sans risque. Éteint : une fenêtre ordinaire, avec sa barre de "
            "titre. Une résolution plus petite que l'écran reste une fenêtre dans les deux cas.",
            onglet="affichage"),
    Reglage("format_image", "Accio.Game", "AspectRatio",
            "Format d'image",
            "Le format de l'image. « D'origine » laisse faire le jeu ; choisissez celui de votre écran "
            "(16:10, 21:9, 32:9) si l'image est étirée.",
            choix=tuple(v for v, _ in FORMATS), zero="D'origine", noms_choix=FORMATS,
            onglet="affichage"),
    Reglage("format_image_hp4", "Accio.Game", "AspectRatio",
            "Format d'image",
            "« Celui de l'écran » suit la résolution choisie. « 4:3 » rend la vue d'origine, étirée sur un "
            "écran large.",
            choix=tuple(v for v, _ in FORMATS_AUTO), zero="Celui de l'écran", noms_choix=FORMATS_AUTO,
            onglet="affichage", correctif_min=(2, 6, 14)),
    Reglage("champ_vision", "Accio.Game", "FOV",
            "Champ de vision",
            "Élargit l'angle de vue de la caméra : on voit davantage autour du personnage, "
            "surtout utile sur un écran large. Il vaut partout, course comprise : au-delà de "
            "×1,15, courir donne une impression de vitesse excessive. « D'origine » garde la "
            "vue du jeu.",
            choix=(0, 1.15, 1.25, 1.4), zero="D'origine", format_choix="×{}",
            onglet="affichage"),
    # Quidditch (`d3d8.dll`, correctif 2.6.7) : le jeu dessinait toujours pour un écran 4:3. Format, champ
    # de vision et `KeepShape` (textes, icônes, films) vus en jeu.
    Reglage("format_image_quidditch", "Accio.Game", "AspectRatio",
            "Format d'image",
            "« Celui de l'écran » montre plus de terrain sur les côtés, sans étirer les joueurs. « 4:3 » rend "
            "la vue d'origine, étirée sur un écran large.",
            choix=tuple(v for v, _ in FORMATS_AUTO), zero="Celui de l'écran", noms_choix=FORMATS_AUTO,
            onglet="affichage"),
    Reglage("champ_vision_quidditch", "Accio.Game", "FOV",
            "Champ de vision",
            "Élargit l'angle de vue de la caméra : on voit davantage de terrain autour du joueur. "
            "« D'origine » garde la vue du jeu.",
            choix=(0, 1.15, 1.25, 1.4), zero="D'origine", format_choix="×{}",
            onglet="affichage"),
    Reglage("formes_quidditch", "Accio.Game", "KeepShape",
            "Textes et films sans étirement",
            "Sur un écran large, les textes, les icônes et les films gardent leur forme. Éteint, ils sont "
            "étirés en largeur, comme dans le jeu d'origine.",
            onglet="affichage", beta=True),
    # HP5 et HP6 : leur moteur prend l'angle de vue en largeur, calé pour le 16:9 ; plus large, il coupait la hauteur.
    Reglage("hauteur_gardee", "Accio.Game", "KeepFovHeight",
            "Image entière en écran large",
            "Avec un format plus large que le 16:9 (21:9, 32:9), l'image montre plus de décor sur les côtés. "
            "Éteint : la vue du jeu, coupée en haut et en bas.",
            onglet="affichage", correctif_min=(2, 6, 14)),
    Reglage("taille_sous_titres", "Accio.Game", "SubtitleScale",
            "Taille des sous-titres",
            "Agrandit les sous-titres, plus faciles à lire de loin ou sur un petit écran.",
            choix=(1, 1.25, 1.5, 2), zero="D'origine", format_choix="×{}",
            onglet="affichage", se_voit=True, correctif_min=(2, 6, 14)),
    # HP1 à HP3, [Accio.Subtitles] du correctif (`source/subtitles.h`) : les répliques dessinées par la DLL. La
    # section est neuve : une DLL qui ne la connaît pas ne montre aucun de ces réglages.
    Reglage("st_modernes", "Accio.Subtitles", "Modern",
            "Sous-titres modernes",
            "Des sous-titres nets à toutes les résolutions, avec la police, la taille et les couleurs choisies "
            "ci-dessous. Éteint : ceux du jeu.",
            onglet="affichage", se_voit=True),
    Reglage("st_bandes", "Accio.Subtitles", "Bars",
            "Bandes noires",
            "« Toujours » : comme dans le jeu, même quand un personnage vient simplement parler. "
            "« Cinématiques » : seulement pendant les scènes. « Jamais » : l'image reste entière.",
            choix=(2, 1, 0), zero="Toujours", etiquettes=((1, "Cinématiques"), (0, "Jamais")),
            onglet="affichage", se_voit=True),
    Reglage("st_police", "Accio.Subtitles", "Font",
            "Police des sous-titres",
            "« Dyslexie » : OpenDyslexic, une police pensée pour les personnes dyslexiques.",
            choix=(0, 1, 2), zero="Du jeu", etiquettes=((1, "Simple"), (2, "Dyslexie")),
            onglet="affichage", se_voit=True, depend_de="st_modernes"),
    Reglage("st_taille", "Accio.Subtitles", "Size",
            "Taille des sous-titres",
            "Agrandit les sous-titres, plus faciles à lire de loin ou sur un petit écran. Dans une bande noire, "
            "une longue réplique se réduit pour y tenir.",
            choix=(1, 1.25, 1.5), zero="Normale", etiquettes=((1.25, "Grande"), (1.5, "Très grande")),
            onglet="affichage", se_voit=True, depend_de="st_modernes"),
    Reglage("st_couleur", "Accio.Subtitles", "Color",
            "Couleur du texte",
            "La couleur des sous-titres, sauf le nom de celui qui parle.",
            choix=tuple(v for v, _ in COULEURS_SOUS_TITRES), zero="Blanc cassé", noms_choix=COULEURS_SOUS_TITRES,
            onglet="affichage", se_voit=True, depend_de="st_modernes"),
    Reglage("st_couleur_deux", "Accio.Subtitles", "SecondColor",
            "Couleur de la deuxième langue",
            "Une autre couleur aide à suivre une seule des deux langues. La deuxième langue se choisit dans la page "
            "« Langue ».",
            choix=("same", *(v for v, _ in COULEURS_SOUS_TITRES)), zero="Comme la première",
            noms_choix=(("same", ""), ("f7f3e6", "Blanc cassé"), *COULEURS_SOUS_TITRES[1:]),
            onglet="affichage", se_voit=True, depend_de="st_modernes"),
    Reglage("st_noms_couleur", "Accio.Subtitles", "NameColors",
            "Noms en couleur",
            "Le nom de celui qui parle a sa propre couleur. Il s'affiche ou se cache dans « Accessibilité ».",
            onglet="affichage", se_voit=True, depend_de="st_modernes"),
    Reglage("st_fond", "Accio.Subtitles", "Background",
            "Fond derrière le texte",
            "Un fond sombre derrière les sous-titres quand il n'y a pas de bande noire. « Aucun » : les lettres gardent "
            "un contour sombre.",
            choix=(0, 65, 82, 100), zero="Aucun", etiquettes=((65, "Léger"), (82, "Sombre"), (100, "Plein")),
            onglet="affichage", se_voit=True, depend_de="st_modernes"),
    # HP6, [Accio.Game] AdaptiveFov du correctif (VU nuit, livré allumé ; clé absente = allumé) :
    # au-delà de ×1,15, la course faisait « TGV » et la caméra voyait à travers les vêtements de Harry.
    Reglage("fov_course", "Accio.Game", "AdaptiveFov",
            "Vue resserrée en courant",
            "Quand le champ de vision est élargi, la caméra revient doucement à la vue du jeu pendant que "
            "Harry court : la course ne donne plus une impression de vitesse excessive. Éteint, le champ de "
            "vision choisi vaut partout.",
            onglet="affichage", depend_de="champ_vision"),
    # HP6, source/camera.cpp du correctif, éteintes dans l'ini livré. La version 2.6 : avant elle, la caméra
    # libre pouvait poser Harry hors de toute cellule. La 2.6.14 : zoom, inclinaison, F7, et la caméra libre de HP5.
    # L'orbite va avec le retour de distance : sans lui, la caméra rapprochée par un mur ne recule plus. En bêta :
    # combats et passages étroits pas vus.
    Reglage("camera_libre", "Accio.Game", "FreeCamera",
            "Caméra libre",
            "Pour les photos : F9, ou les deux sticks enfoncés ensemble, fige le jeu et libère la caméra ; la même commande rend la main. La molette zoome, W et C penchent l'image, X la remet droite. F7 laisse vivre la scène, F8 pose Harry là où se trouve la caméra.",
            defaut=False, onglet="affichage", beta=True, correctif_min=(2, 6, 14)),
    Reglage("camera_orbite", "Accio.Game", "CameraOrbit",
            "Caméra qui ne tourne pas seule",
            "La caméra ne tourne plus toute seule quand Harry marche de côté : seuls la souris et le stick droit tournent la vue.",
            defaut=False, onglet="affichage", beta=True, correctif_min=(2, 6),
            cles_liees=(("CameraDistanceReturn", "2"),)),
    # [Accio.Window] Monitor du correctif (2026-11-24, ticket #47 ; VU : HP4 en 3840x2160 sur
    # l'écran 4K secondaire, essais 76-77) : fenêtre ET carte graphique de l'écran DISPLAYN de Windows ; 0 = là
    # où Windows le met. Il passe avant « Toujours sur l'écran principal ».
    Reglage("ecran_jeu", "Accio.Window", "Monitor",
            "Écran du jeu",
            "Avec plusieurs écrans, ouvre le jeu sur l'écran choisi, avec ses résolutions : un jeu sur un "
            "écran 4K secondaire y prend vraiment la 4K. Le numéro est celui des paramètres d'affichage de "
            "Windows. Un écran choisi passe avant « Toujours sur l'écran principal ». « Celui de Windows » "
            "laisse Windows décider ; un écran débranché aussi.",
            choix=(0, 1, 2, 3, 4), zero="Celui de Windows", format_choix="Écran {}",
            onglet="affichage", correctif_min=(2, 5)),
    Reglage("ecran_principal", "Accio.Window", "UsePrimaryMonitor",
            "Toujours sur l'écran principal",
            "Avec plusieurs écrans, ouvre toujours le jeu sur l'écran principal de Windows. "
            "Éteint, il s'ouvre sur l'écran où il démarre.",
            defaut=False, onglet="affichage"),
    Reglage("premier_plan", "Accio.Window", "AlwaysOnTop",
            "Toujours au premier plan",
            "En mode fenêtre, garde le jeu devant toutes les autres fenêtres, même quand vous"
            " cliquez ailleurs.",
            defaut=False, onglet="affichage"),
    # ── Jeu, commandes, performances ──
    Reglage("arriere_plan", "Accio.Window", "KeepRunningInBackground",
            "Continuer à tourner après un Alt+Tab",
            "Le jeu ne se fige plus quand une autre fenêtre passe devant, et reprend le "
            "clavier dès qu'on revient."),
    # MuteInBackground (source/mute.h du correctif), dans les trois DLL :
    # le mélangeur de Windows coupe la session du jeu. Lu au démarrage du jeu.
    Reglage("son_arriere_plan", "Accio.Window", "MuteInBackground",
            "Couper le son quand le jeu est derrière",
            "Le son se coupe quand une autre fenêtre passe devant, et revient avec le jeu.",
            defaut=False),
    # Le même pour HP3 (dinput8.ini), sous un AUTRE identifiant : un launcher 1.3.0
    # masquait toute la page Image de HP3 dès qu'un réglage du correctif y était
    # déclaré. Il ignore un identifiant qu'il ne connaît pas.
    Reglage("son_arriere_plan_hp3", "Accio.Window", "MuteInBackground",
            "Couper le son quand le jeu est derrière",
            "Le son se coupe quand une autre fenêtre passe devant, et revient avec le jeu.",
            defaut=False),
    Reglage("limite_fps", "Accio.Window", "FPSLimit",
            "Limite d'images par seconde",
            "Plafonne le nombre d'images calculées : l'ordinateur chauffe moins et fait moins"
            " de bruit. Pour un speedrun, restez à 60 au plus, comme le jeu d'origine.",
            choix=LIMITES_FPS, zero="Aucune", onglet="perfs"),
    # HP7 partie 1 : au-delà de 60 images/s, ses cinématiques passent en accéléré. Même
    # clé, choix bornés ; le correctif tient aussi `FPSCeiling=60` si l'ini dit plus.
    Reglage("limite_fps_60", "Accio.Window", "FPSLimit",
            "Limite d'images par seconde",
            "Ce jeu ne doit pas dépasser 60 images par seconde : au-delà, ses cinématiques "
            "passent en accéléré. 30 fait moins chauffer l'ordinateur.",
            choix=(60, 30), zero="60 (vitesse normale)", onglet="perfs"),
    # HP5 seul (issue #28) : le moteur avance par pas fixes de 50 ms et ne lit la souris
    # que dans ce pas ; SimulationStep=16 le passe à 16 ms, avec rattrapage. Mesuré :
    # souris lue 125 fois/s au lieu de 40, même vitesse de marche. StepTimers=1 (défaut
    # depuis la 2.4.0) garde les systèmes qui comptent les pas ; reste le geste de
    # baguette, trop vite.
    Reglage("camera_fluide", "Accio.Game", "SimulationStep",
            "Caméra",
            "Le jeu ne lit la souris et la manette que 20 fois par seconde, quel que soit le nombre d'images : la caméra avance par petits à-coups. « Fluide » les lit 62 fois par seconde ; Harry garde sa vitesse. Les gestes des sorts gardent leur rythme d'origine. Connu : quelques objets soulevés par Wingardium bougent un peu plus vite.",
            choix=(0, 16), zero="D'origine", etiquettes=((16, "Fluide"),), onglet="perfs", beta=True),
    # HP4, HP5, HP6 (issues #28 et #29) : la boucle rend chaque image à un temps virtuel qui avance de
    # 1000/FrameRateCap ; sous une limite plus basse que le plafond, l'image avance par à-coups alors que les
    # images arrivent régulièrement. 1 = l'image est rendue au temps de l'horloge. Mesuré à 60 Hz, limite 60,
    # plafond 120 : ~3 600 images par minute à un temps faux avec 0, presque aucune avec 1. Livré à 1 ; une clé
    # absente vaut 0.
    Reglage("images_a_l_heure", "Accio.Game", "RealFrameTime",
            "Mouvement sans saccade",
            "Sous une limite d'images plus basse que celle du jeu (60 sur un écran à 60 Hz), le jeu avance par "
            "petites saccades : ses images arrivent régulièrement, mais chacune montre le monde trop tôt ou trop "
            "tard. Allumé, chaque image montre le monde à l'instant où elle s'affiche.",
            defaut=False, onglet="perfs"),
    # HP6 : le fil d'entrées-sorties du jeu lisait un fichier déjà fermé pendant l'arrêt, d'où un plantage
    # 0xC0000005 à la fermeture de la fenêtre (6 sur 6 sans la garde, 0 sur 6 avec). Livré à 1, comme une clé
    # absente.
    Reglage("fermeture_sans_plantage", "Accio.Game", "ClosedFileGuard",
            "Fermeture sans plantage",
            "En se fermant, le jeu lisait encore un fichier qu'il venait de fermer, et plantait. Allumé, cette "
            "lecture est sautée et le jeu se ferme proprement.",
            defaut=True, onglet="perfs"),
    # HP4, [Accio.Game] AudioStreamGuard du correctif : deux secondes après « Oui » à la sauvegarde automatique, le
    # jeu lisait parfois un flux de son avant que son tampon existe (environ un démarrage sur dix). Livré à 1 ; une
    # réparation, comme `fermeture_sans_plantage` : la règle « toute clé livrée se règle ».
    Reglage("sauvegarde_sans_plantage", "Accio.Game", "AudioStreamGuard",
            "Sauvegarde automatique sans plantage",
            "Juste après « Oui » à la sauvegarde automatique, le jeu lisait parfois un son pas encore prêt, et "
            "plantait (environ une partie sur dix). Allumé, cette lecture compte pour vide et le jeu continue.",
            defaut=True, onglet="perfs"),
    # HP5, [Accio.Game] VideoStreamGuard du correctif 2.6.2 : au démarrage, le jeu cherchait sans fin un morceau de
    # vidéo et restait figé sur le journal. Livré à 1 ; une DLL plus ancienne ignore la clé.
    Reglage("demarrage_sans_blocage", "Accio.Game", "VideoStreamGuard",
            "Démarrage sans blocage",
            "Au démarrage, le jeu restait parfois figé sur le journal, à chercher sans fin un morceau de vidéo. "
            "Allumé, il abandonne au bout d'une fraction de seconde et continue.",
            defaut=True, onglet="perfs", correctif_min=(2, 6)),
    # HP7 partie 1, [Accio.Game] SkipIntro du correctif 2.6.5 : la vidéo des logos (E3_logo.vp6) n'est pas mise
    # en file, le jeu suit son propre chemin « fichier absent » et montre le titre tout de suite (VU aux essais
    # 63 et 65 du 2026-12-10). Livré éteint, comme le jeu d'origine.
    Reglage("passer_logos", "Accio.Game", "SkipIntro",
            "Passer les logos au démarrage",
            "Le jeu s'ouvre directement sur l'écran titre, sans les logos des éditeurs (une douzaine de "
            "secondes). Éteint, ils passent comme dans le jeu d'origine.",
            defaut=False, onglet="demarrage", correctif_min=(2, 6, 5)),
    # Le même dans HP4 (`AVea`, `AVwbie`) : vu en jeu, neuf secondes de moins.
    Reglage("passer_logos_hp4", "Accio.Game", "SkipIntro",
            "Passer les logos au démarrage",
            "Le jeu s'ouvre directement sur l'écran titre, sans les logos des éditeurs (une dizaine de "
            "secondes). Éteint, ils passent comme dans le jeu d'origine.",
            defaut=False, onglet="demarrage", correctif_min=(2, 6, 14)),
    # Le même dans Quidditch (`movies/eag`, `wb` et `Qintro`, environ 80 s) : vu en jeu jusqu'au titre.
    Reglage("passer_films_quidditch", "Accio.Game", "SkipIntro",
            "Passer les films au démarrage",
            "Le jeu s'ouvre directement sur l'écran titre, sans les logos ni le film d'ouverture (environ une "
            "minute et demie). Éteint, ils passent comme dans le jeu d'origine.",
            defaut=False, onglet="demarrage", beta=True),
    # Quidditch, vu en jeu : lancé derrière une autre fenêtre, il ignorait chaque touche.
    Reglage("clavier_quidditch", "Accio.Window", "RetakeInputOnReturn",
            "Clavier prêt dès le lancement",
            "Le jeu ignorait parfois le clavier jusqu'à un Alt+Tab. Allumé, il le prend dès que sa fenêtre "
            "passe devant.",
            onglet="commandes"),
    Reglage("synchro_verticale", "Accio.Graphics", "VSync",
            "Synchronisation verticale",
            "Cale les images sur la fréquence de l'écran : plus de déchirure horizontale "
            "quand la caméra tourne. En contrepartie, un peu plus de délai entre la souris et"
            " l'image. Avec une limite d'images qui ne divise pas la fréquence de l'écran, le"
            " jeu peut retomber à la moitié de celle-ci (144 sur un écran à 180 Hz donne 90"
            " images) : choisissez alors une autre limite.",
            defaut=False, onglet="perfs"),
    Reglage("touches_zqsd", "Accio.Keys", "",
            "Déplacement {} et sorts à la souris",
            "Se déplacer avec {0}, Charme au clic gauche, Maléfice au clic droit, Accio sur "
            "{1}, Extremos sur {2}. Les touches d'origine continuent de marcher, sauf {3}, "
            "qui fait reculer.", onglet="commandes"),
    # HP7a et HP7b, [Accio.Game] HoldToCast du correctif (ticket #81, `source/hold.h`) : lu par d3d9.dll pour la
    # souris et par xinput1_3.dll pour la gâchette droite. Livré à 0 ; vu en jeu à la souris dans les deux parties.
    Reglage("sort_maintenu", "Accio.Game", "HoldToCast",
            "Sorts à la suite en tenant le bouton",
            "Garder le clic gauche ou la gâchette droite enfoncés lance des sorts à la suite, sans "
            "cliquer à chaque fois. Un clic bref lance toujours un seul sort.",
            defaut=False, onglet="commandes", correctif_min=(2, 6, 6)),
    # [Accio.Controller] est lu par le xinput1_3.dll du correctif (HP5-HP7b) ;
    # HP4 n'a pas cette DLL, son correctif lit sa propre clé dans [Accio.Game].
    Reglage("manette_playstation", "Accio.Controller", "PlayStation",
            "Accepter les manettes PlayStation",
            "Une manette PlayStation 4 ou 5 branchée est vue comme une manette Xbox, que le "
            "jeu connaît. Éteignez-le si Steam Input ou DS4Windows la convertissent déjà : le"
            " jeu la verrait deux fois.", onglet="manette"),
    # HP4 ne connaît que des manettes de 2005 : son correctif lui apprend la DualShock 4,
    # la DualSense, et montre une manette Xbox comme une DualShock 4 (correctif 2.3.0).
    Reglage("manette_playstation_hp4", "Accio.Game", "PlayStationController",
            "Accepter les manettes PlayStation et Xbox",
            "Ce jeu ne connaît que des manettes de 2005 : allumé, il reconnaît aussi les "
            "manettes PlayStation 4 ou 5 et Xbox. Éteignez-le si Steam Input ou DS4Windows "
            "convertissent déjà la manette : le jeu la verrait deux fois.", onglet="manette"),
    # HP5 et HP6 : au démarrage, sans manette vue, le jeu remplace le choix « manette »
    # par « clavier », en mémoire et au registre (issue #60).
    Reglage("manette_gardee", "Accio.Game", "KeepPadChoice",
            "Garder le choix de la manette",
            "Une manette branchée après le lancement est prise en compte, et le jeu ne repasse "
            "plus au clavier pour les parties suivantes. Éteint, branchez-la avant de lancer le jeu.",
            defaut=True, onglet="manette", correctif_min=(2, 6, 13)),
    Reglage("vibrations", "Accio.Controller", "Rumble",
            "Vibrations (manette PlayStation en USB)",
            "Les vibrations d'une manette PlayStation branchée en USB. Sans effet en "
            "Bluetooth.", onglet="manette"),
    # ── Qualité d'image (préréglages, puis le détail) ──
    # HP4, HP5 et HP6 : dans le correctif, le FXAA porte aussi l'étalonnage, le
    # SSAO, le bloom et les rayons ; l'éteindre les éteint tous, et le texte du
    # réglage le dit.
    Reglage("lissage", "Accio.Graphics", "FXAA",
            "Adoucir les contours",
            "Adoucit les escaliers au bord des personnages et du décor (cheveux, vêtements, "
            "toiles de tente), avec un léger renforcement de la netteté. Il porte aussi les "
            "effets ci-dessous : l'éteindre éteint ombres de contact, « Halo ajouté par Accio », "
            "rayons et couleurs.",
            defaut=False, technique="FXAA", onglet="image", cout=(("GPU", 1),), se_voit=True),
    Reglage("nettete", "Accio.Graphics", "Sharpness",
            "Netteté du lissage",
            "Rend du piqué à l'image que le lissage (FXAA) adoucit : contours et textures "
            "plus nets. Trop fort, un liseré clair apparaît autour des contours.",
            choix=tuple(v for v, _ in NETTETES), zero="Aucune", etiquettes=NETTETES, chiffre=True,
            onglet="image", cout=(("GPU", 1),), depend_de="lissage"),
    # Ticket #41, VU par Ludo sur HP5 le 2026-11-21 (grand escalier, paires F12 FXAA / SMAA) : « corrige déjà pas
    # mal d'escaliers ». Clé SMAA du correctif (06e9287) : les correctifs d'avant l'ignorent ; déclarée au
    # catalogue pour HP4, HP5 et HP6. Allumé par le seul préréglage Maximale (décision de Ludo).
    Reglage("smaa", "Accio.Graphics", "SMAA",
            "Lissage SMAA",
            "Avec « Adoucir les contours », lisse les escaliers des contours par le SMAA au lieu du "
            "FXAA : bords plus nets et plus réguliers, surtout sans résolution de rendu agrandie. "
            "Les lignes plus fines qu'un pixel (moulures des cadres) restent. Un peu plus "
            "exigeant ; éteint, le FXAA reprend, pour les cartes modestes.",
            defaut=False, technique="SMAA", onglet="image", cout=(("GPU", 1),), se_voit=True,
            depend_de="lissage"),
    # HP4 et HP6. Pas HP5 : avec son SSAO, le MSAA n'atteint pas la scène (la profondeur
    # lue ne se multi-échantillonne pas en Direct3D 9).
    Reglage("anticrenelage", "Accio.Graphics", "Antialiasing",
            "Anticrénelage",
            "Lisse les contours des personnages et du décor en calculant plusieurs points par"
            " pixel. Plus le nombre est grand, plus c'est lisse, et plus la carte graphique "
            "travaille. L'allumer éteint les ombres de contact, qui l'empêchent d'atteindre "
            "le décor.",
            choix=ECHANTILLONS_MSAA, zero="Éteint", format_choix="×{}",
            technique="MSAA", onglet="image", cout=(("GPU", 2),), se_voit=True, exclut="occlusion"),
    # HP4 et HP6 : sous le seul MSAA, les bords découpés (cheveux, feuilles, herbe) restent
    # en escalier ; le correctif les suréchantillonne sur carte NVIDIA. Coût : 1 % low
    # 101 → 76 sur HP6 en 2560×1440, 94 → 84 sur HP4 (RTX 2060 SUPER). Sans effet sans MSAA.
    Reglage("anticrenelage_transparence", "Accio.Graphics", "TransparencyAntialiasing",
            "Cheveux et feuillage lissés",
            "Avec l'anticrénelage, lisse aussi les pointes des cheveux, les feuilles et "
            "l'herbe. Cartes NVIDIA seulement ; demande plus à la carte graphique là où il y "
            "a beaucoup de feuillage.", defaut=False,
            onglet="image", cout=(("GPU", 2),), depend_de="anticrenelage"),
    # HP5 : son occlusion ambiante ferme le MSAA à la scène ; le suréchantillonnage (image
    # calculée en ×2 puis réduite) lisse quand même. Coût en 2560×1440, RTX 2060 SUPER :
    # moyenne 120 → 84, 1 % low 82 → 39. La première valeur (1) est l'« éteint » du
    # correctif. ×1,5 (un peu plus de deux fois les pixels) est le défaut de HP4 et HP6.
    Reglage("surechantillonnage", "Accio.Graphics", "SSAAFactor",
            "Résolution de rendu",
            "Calcule l'image en plus grand puis la réduit : contours, cheveux, feuillages et "
            "détails lointains nettement plus fins. Le réglage qui se voit le plus, et le "
            "plus exigeant : ×2 est pour les PC puissants. Aucune limite : sur un écran 4K, ×2 "
            "calcule une image de 7680×4320 ; si le jeu rame ou se ferme, baissez-le.",
            choix=(1, 1.5, 2), zero="Éteint", format_choix="×{}",
            technique="suréchantillonnage", onglet="image", cout=(("GPU", 3),), se_voit=True),
    # Les effets du correctif (HP4-HP6), tous allumés dans les ini livrés ; F8 (CompareKey)
    # les montre éteints. Tous passent par le FXAA.
    Reglage("filtrage", "Accio.Graphics", "AnisotropicFiltering",
            "Netteté des sols et des murs",
            "Sols, murs et chemins vus en biais restent nets au lieu de devenir flous "
            "(filtrage anisotrope). Presque gratuit sur une carte récente.",
            choix=FILTRAGES, zero="Éteint", format_choix="×{}",
            technique="filtrage anisotrope", onglet="image", cout=(("GPU", 1),), se_voit=True),
    Reglage("textures_lointaines", "Accio.Graphics", "TextureLODBias",
            "Textures lointaines",
            "Garde les textures nettes plus loin : sols, murs et chemins restent détaillés au"
            " lieu de flouter avec la distance. Un réglage fort peut faire scintiller "
            "certaines surfaces.",
            choix=tuple(v for v, _ in NETTETES_LOINTAINES), zero="D'origine",
            etiquettes=NETTETES_LOINTAINES, chiffre=True, onglet="image", cout=(("GPU", 1),)),
    Reglage("feuillage_lointain", "Accio.Graphics", "MipmapCoverage",
            "Feuillage dense au loin",
            "Feuilles, cheveux et grilles gardent leur densité au loin, au lieu de "
            "s'éclaircir puis de disparaître. Surtout visible dans les forêts.",
            defaut=False, onglet="image", cout=(("GPU", 1),)),
    # HP6, vu en jeu avec le feuillage dense : la ligne de forêt sur
    # la montagne et le grand pin du cercle de pierres s'épaississent, 120 images/s
    # des deux côtés (notes/HP6.md du correctif).
    Reglage("mipmaps_fins", "Accio.Graphics", "MipmapFilter",
            "Arbres lointains plus fournis",
            "Forêts et arbres lointains gardent leur feuillage au lieu de fondre dans la pente.",
            defaut=False, onglet="image", cout=(("GPU", 1),)),
    # HP5 et HP6, lu au démarrage seulement : 1 = les .dds de accio_remplacements\ à côté de l'exe prennent la place
    # des textures du jeu ; sans ce dossier, l'image ne change pas. Pas dans les PREREGLAGES : il dépend d'un
    # pack que le joueur apporte (`pack_textures`). Coût « RAM » : la mémoire vidéo n'a pas de repère à elle.
    Reglage("textures_hd", "Accio.Graphics", "TextureReplace",
            "Textures HD",
            "Remplace les textures du jeu par des versions plus détaillées : murs, sols et décor plus nets de près. "
            "Il faut un pack de textures, à installer juste en dessous ; sans lui, ce réglage ne change rien. "
            "Demande plus de mémoire vidéo.",
            defaut=False, onglet="image", cout=(("GPU", 1), ("RAM", 1)), se_voit=True, beta=True),
    Reglage("occlusion", "Accio.Graphics", "SSAO",
            "Ombres de contact",
            "Assombrit les recoins, le pied des murs et le contact des objets : le décor "
            "gagne en relief (occlusion ambiante). Les allumer éteint l'anticrénelage (MSAA).",
            defaut=False, onglet="image", cout=(("GPU", 2),), se_voit=True,
            depend_de="lissage", exclut="anticrenelage"),
    # HP4-HP6, les dosages des effets du correctif (settings.cpp : SSAOStrength 0,50 et SSAORadius 6 quand
    # la clé manque, sans borne ; BloomThreshold 0-1, GodRaysDecay 0,80-0,999). Le premier choix est la
    # valeur d'une clé absente ; l'ini livré peut porter un autre cran (HP4 : BloomStrength 0,25).
    Reglage("force_occlusion", "Accio.Graphics", "SSAOStrength",
            "Force des ombres de contact",
            "Plus ou moins sombres, les recoins et le pied des murs. Seulement avec « Ombres de contact ».",
            choix=(0.5, 0.3, 0.75), zero="Moyennes", etiquettes=((0.3, "Légères"), (0.75, "Marquées")),
            chiffre=True, onglet="image", se_voit=True, depend_de="occlusion"),
    Reglage("portee_occlusion", "Accio.Graphics", "SSAORadius",
            "Étendue des ombres de contact",
            "Jusqu'où l'ombre d'un recoin déborde sur le mur et le sol autour de lui. Seulement avec « Ombres "
            "de contact ».",
            choix=(6, 4, 9), zero="Moyenne", etiquettes=((4, "Courte"), (9, "Longue")),
            chiffre=True, onglet="image", depend_de="occlusion"),
    # « Expérimental » dans l'ini livré : agrandit aussi les reflets. En bêta (audit UI f101) :
    # l'étiquette dit l'essai, la fiche n'a plus à dire « à vos risques ».
    Reglage("ombres_nettes", "Accio.Graphics", "ShadowMapScale",
            "Définition des ombres",
            "Calcule les ombres portées en plus fin : des bords nets au lieu de flous et "
            "crénelés. Agrandit aussi les reflets et demande plus de mémoire vidéo. Sur Le "
            "Prince de Sang-Mêlé, ×4 tache les personnages dehors quand la caméra tourne.",
            choix=(1, 2, 4), zero="D'origine", format_choix="×{}",
            onglet="image", cout=(("GPU", 2), ("RAM", 1)), beta=True),
    # HP5, vu en jeu depuis la DLL seule : bords des ombres de Harry
    # et Ron adoucis, forme gardée. HP6 au catalogue 0.61 : VU caméra fixe, avec
    # ShadowTextureSize=512 ; caméra en mouvement, pas encore vu (les ombres ×4 y tachaient).
    Reglage("ombres_douces", "Accio.Graphics", "SoftShadows",
            "Ombres douces",
            "Adoucit le bord des ombres portées, découpé en escalier dans le jeu livré, comme "
            "une vraie ombre au soleil. Leur forme ne change pas.",
            defaut=False, onglet="image", cout=(("GPU", 1),), se_voit=True, beta_pour=("hp6",)),
    # HP5 et HP6, [Accio.Graphics] ShadowTextureSize du correctif (game.cpp, `SizeShadowTextures` : 128 livré).
    # VU à 512 : HP5 le 2026-10-21 soir (livré depuis), HP6 le 2026-10-21 aux pierres dressées (silhouette de
    # l'ombre plus nette, tête et épaules). Toute autre valeur que 128 à 2048 en puissance de deux : livré.
    Reglage("ombres_fines", "Accio.Graphics", "ShadowTextureSize",
            "Précision des ombres",
            "Le jeu dessine ses ombres dans de petites images (128 points de côté). Plus grandes, les "
            "silhouettes des ombres sont plus nettes, la tête et les épaules en particulier. Contrairement à "
            "« Définition des ombres », les reflets ne changent pas.",
            choix=(0, 512, 1024, 2048), zero="D'origine",
            etiquettes=((512, "Fine"), (1024, "Très fine"), (2048, "La plus fine")),
            onglet="image", cout=(("GPU", 1), ("RAM", 1)), se_voit=True),
    # HP5 et HP6 : la carte d'ombre du jeu floutée avant d'être lue ; la valeur est l'écart entre les
    # prélèvements, en texels de la carte.
    Reglage("ombres_floutees", "Accio.Graphics", "ShadowBlur",
            "Bord des ombres flouté",
            "Floute le contour des ombres portées avant que le jeu les pose sur le décor : toutes les "
            "ombres gagnent un bord plus doux, sans changer de forme. S'ajoute aux ombres douces.",
            choix=(0, 1, 2, 4), zero="D'origine",
            etiquettes=((1, "Léger"), (2, "Moyen"), (4, "Fort")),
            onglet="image", cout=(("GPU", 1),), se_voit=True, beta=True),
    # HP4 : plus de braises et d'escarbilles autour du feu, rien de cassé. HP6 : stable à
    # 120, rien de visible sur la scène essayée. 20 = livré.
    Reglage("particules_lointaines", "Accio.Graphics", "ParticleCullDistance",
            "Braises et étincelles plus loin",
            "Le jeu ne dessine les petites particules (braises, étincelles, poussière) que "
            "tout près de la caméra. Ce réglage les montre plus loin : il en vole davantage "
            "autour des feux et des sorts.",
            choix=(0, 60, 100), zero="D'origine",
            etiquettes=((60, "Trois fois plus loin"), (100, "Cinq fois plus loin")),
            onglet="image", cout=(("GPU", 1),), beta_pour=("hp6",)),
    # HP6 : 1 = le jeu ne dessine que les cellules qu'un passage relie à celle de la vue (des pans du parc
    # manquent, terrain de Quidditch et volière) ; 2 = tout ce qui est chargé pendant le vol de la caméra
    # libre ; 0 = toujours, sans perte d'images jusqu'à 180 par seconde. Une clé absente vaut 1 ; l'ini livré
    # porte 2.
    Reglage("decor_entier", "Accio.Graphics", "ZoneCulling",
            "Décor entier affiché",
            "Le jeu ne dessine que les parties du parc reliées par un passage à l'endroit d'où l'on regarde : hors de la vue de Harry, des objets disparaissent. "
            "« En caméra libre » les garde pendant le vol, « Toujours » aussi en jouant. Demande plus à la carte graphique et au processeur : à laisser « D'origine » sur un PC modeste.",
            choix=(1, 2, 0), zero="D'origine",
            etiquettes=((2, "En caméra libre"), (0, "Toujours")),
            onglet="image", cout=(("GPU", 2), ("CPU", 2)), se_voit=True, beta=True),
    # HP5 et HP6, [Accio.Graphics] ModelLodBias du correctif (ticket #52 ; VU). Livré allumé :
    # les archives d'avant portent 0, que `livrer_modeles_detailles` passe à -8 une fois.
    Reglage("modeles_detailles", "Accio.Graphics", "ModelLodBias",
            "Visages et modèles détaillés",
            "De loin, le jeu remplace les personnages et les objets par des versions simplifiées : les visages deviennent grossiers à quelques mètres. « Toujours » garde leur version détaillée à toute distance.",
            choix=(0, -8), zero="D'origine", etiquettes=((-8, "Toujours"),),
            onglet="image", cout=(("GPU", 1),), se_voit=True),
    # HP4, [Accio.Graphics] CullDistance et MaxFarClip du correctif (livrés 64 et 100 dans l'exe ; la clé
    # absente ou 0 les laisse). Posés ensemble le 2026-10-22 au camping de la Coupe du monde (16 et 1000) :
    # rien de cassé, mais le camping est fermé. En bêta jusqu'à un extérieur dégagé (lac, Forêt).
    Reglage("petits_objets_lointains", "Accio.Graphics", "CullDistance",
            "Petits objets au loin",
            "Le jeu cesse de dessiner un petit objet du décor dès qu'il paraît petit à l'écran. « Plus loin » "
            "les garde plus longtemps, « Tous » presque toujours.",
            choix=(0, 16, 1), zero="D'origine", etiquettes=((16, "Plus loin"), (1, "Tous")),
            onglet="image", cout=(("GPU", 1), ("CPU", 1)), beta=True),
    Reglage("horizon", "Accio.Graphics", "MaxFarClip",
            "Horizon plus loin",
            "Recule la limite au-delà de laquelle la caméra ne dessine plus rien : moins de décor coupé au "
            "loin, dans les grands extérieurs.",
            choix=(0, 1000, 10000), zero="D'origine",
            etiquettes=((1000, "Dix fois plus loin"), (10000, "Cent fois plus loin")),
            onglet="image", cout=(("GPU", 1),), beta=True),
    Reglage("halo", "Accio.Graphics", "Bloom",
            "Halo ajouté par Accio",
            "Les lumières vives (fenêtres, torches, sorts) débordent doucement autour "
            "d'elles.",
            defaut=False, onglet="image", cout=(("GPU", 1),), depend_de="lissage"),
    Reglage("intensite_halo", "Accio.Graphics", "BloomStrength",
            "Force du halo ajouté",
            "Plus ou moins de lumière autour des fenêtres, des torches et des sorts. Seulement avec « Halo "
            "ajouté par Accio ».",
            choix=(0.35, 0.2, 0.5), zero="Moyenne", etiquettes=((0.2, "Douce"), (0.5, "Forte")),
            chiffre=True, onglet="image", se_voit=True, depend_de="halo"),
    Reglage("seuil_halo", "Accio.Graphics", "BloomThreshold",
            "Lumières qui ont un halo",
            "À partir de quelle clarté une lumière reçoit le halo : « Davantage » en donne aussi aux lumières "
            "moins vives, « Les plus vives » le garde pour le soleil et les flammes. Seulement avec « Halo "
            "ajouté par Accio ».",
            choix=(0.75, 0.6, 0.9), zero="Les vives",
            etiquettes=((0.6, "Davantage"), (0.9, "Les plus vives")),
            chiffre=True, onglet="image", depend_de="halo"),
    # HP5, lu au démarrage seulement : la part de la lueur DU JEU posée sur l'image, 0 à 100, 100 = clé absente.
    # Indépendante du FXAA et du `halo` (le Bloom du correctif). À 100, le liseré orangé déborde des cheveux et
    # des visages, parti dès 60 (l'ini livré) ; 30 et 0 assombrissent l'image ; 0 éteint aussi la lueur des
    # lampes et des sorts. Pas dans les PREREGLAGES : c'est un goût, pas un coût.
    Reglage("force_halo", "Accio.Graphics", "NativeBloomStrength",
            "Lueur du jeu",
            "La lueur que le jeu pose autour des lumières. « D'origine », elle déborde en liseré orangé autour des "
            "cheveux et des visages ; « Douce » l'en retire et garde celle des lampes et des sorts. Plus bas, l'image "
            "s'assombrit, et « Aucune » éteint aussi la lueur des lampes et des sorts. "
            "Indépendante du « Halo ajouté par Accio » et d'« Adoucir les contours ».",
            choix=(100, 60, 30, 0), zero="D'origine",
            etiquettes=((60, "Douce"), (30, "Faible"), (0, "Aucune")),
            onglet="image", se_voit=True),
    # HP5 et HP6, [Accio.Graphics] NativeBloomSize du correctif (512 livré en Qualité ; 1024 ou 2048, toute
    # autre valeur : livré). HP5 : VU, 1024 livré. HP6 : 1024 léger sur le ciel.
    Reglage("halo_fin", "Accio.Graphics", "NativeBloomSize",
            "Finesse de la lueur du jeu",
            "Le jeu calcule la lueur de ses lumières dans une image plus petite que l'écran. Plus grande, la "
            "lueur est plus fine et bave moins autour des lampes et sur le ciel.",
            choix=(0, 1024, 2048), zero="D'origine", etiquettes=((1024, "Fine"), (2048, "Très fine")),
            onglet="image", cout=(("GPU", 1),)),
    Reglage("rayons", "Accio.Graphics", "GodRays",
            "Rayons de lumière",
            "Des rayons partent des sources de lumière fortes, comme le soleil à travers les "
            "arbres.",
            defaut=False, onglet="image", cout=(("GPU", 1),), depend_de="lissage"),
    Reglage("force_rayons", "Accio.Graphics", "GodRaysStrength",
            "Force des rayons",
            "Des rayons de lumière plus ou moins marqués. Seulement avec « Rayons de lumière ».",
            choix=(0.45, 0.25, 0.7), zero="Moyenne", etiquettes=((0.25, "Douce"), (0.7, "Forte")),
            chiffre=True, onglet="image", se_voit=True, depend_de="rayons"),
    Reglage("longueur_rayons", "Accio.Graphics", "GodRaysDecay",
            "Longueur des rayons",
            "Jusqu'où les rayons s'étirent avant de s'effacer. Seulement avec « Rayons de lumière ».",
            choix=(0.96, 0.92, 0.98), zero="Moyens", etiquettes=((0.92, "Courts"), (0.98, "Longs")),
            chiffre=True, onglet="image", depend_de="rayons"),
    Reglage("couleurs", "Accio.Graphics", "ColorGrading",
            "Couleurs retravaillées",
            "Active la vivacité, le contraste et la vignette ci-dessous, en épargnant les visages. "
            "Éteint : les couleurs d'origine du jeu.",
            defaut=False, onglet="image", se_voit=True, depend_de="lissage"),
    Reglage("vivacite", "Accio.Graphics", "Vibrance",
            "Vivacité des couleurs",
            "Ravive les couleurs ternes sans saturer celles qui le sont déjà. Seulement avec "
            "« Couleurs retravaillées ».",
            choix=tuple(v for v, _ in VIVACITES), zero="Aucune", etiquettes=VIVACITES, chiffre=True,
            onglet="image", se_voit=True, depend_de="couleurs"),
    Reglage("contraste", "Accio.Graphics", "Contrast",
            "Contraste",
            "Creuse l'écart entre zones claires et sombres. Seulement avec « Couleurs "
            "retravaillées ».",
            choix=tuple(v for v, _ in CONTRASTES), zero="D'origine", etiquettes=CONTRASTES,
            chiffre=True, onglet="image", se_voit=True, depend_de="couleurs"),
    Reglage("vignette", "Accio.Graphics", "Vignette",
            "Vignette",
            "Assombrit doucement les coins de l'image pour attirer l'œil vers le centre. « Aucune » "
            "rend des coins aussi clairs que le reste. Seulement avec « Couleurs retravaillées ».",
            choix=tuple(v for v, _ in VIGNETTES), zero="Aucune", etiquettes=VIGNETTES, chiffre=True,
            onglet="image", se_voit=True, depend_de="couleurs"),
    # HP4 à HP7 partie 2 : la correction de Machado (2009), dernière étape de l'image, même sans « Couleurs
    # retravaillées ». Le compteur du correctif est dessiné après : ses couleurs ne changent pas.
    Reglage("daltonien", "Accio.Graphics", "ColorFilter",
            "Aide pour daltoniens",
            "Décale les couleurs qu'on confond vers celles qu'on distingue. Le noir, le blanc et les gris ne changent pas. "
            "Rouge difficile à voir : protanopie. Vert difficile à voir : deutéranopie. Bleu et jaune confondus : "
            "tritanopie.",
            choix=(0, 1, 2, 3), zero="Aucune",
            etiquettes=((1, "Rouge difficile à voir"), (2, "Vert difficile à voir"), (3, "Bleu et jaune confondus")),
            onglet="image", se_voit=True, correctif_min=(2, 6, 14)),
    Reglage("daltonien_force", "Accio.Graphics", "ColorFilterStrength",
            "Force de l'aide pour daltoniens",
            "À baisser si les couleurs changent trop.",
            choix=(1, 0.75, 0.5, 0.25), zero="Entière", etiquettes=((0.75, "Forte"), (0.5, "Moyenne"), (0.25, "Légère")),
            onglet="image", depend_de="daltonien", correctif_min=(2, 6, 14)),
    # HP4-HP6, l'étalonnage du correctif (shaders/fxaa.hlsl, `grade`) : Gain multiplie, Lift ajoute, Gamma
    # est l'exposant (sous 1 = plus clair) ; Temperature et Tint -1 à 1, SplitTone et YellowRestraint 0 à 1.
    # Le premier choix est le neutre, la valeur d'une clé absente. Le jeu d'origine n'a pas d'étalonnage :
    # ses valeurs (`VALEURS_DU_JEU`) sont ces neutres.
    Reglage("tons_moyens", "Accio.Graphics", "Gamma",
            "Luminosité des tons moyens",
            "Éclaircit ou assombrit les tons moyens sans toucher au noir ni au blanc. Seulement avec "
            "« Couleurs retravaillées ».",
            choix=(1, 0.85, 1.15), zero="Neutres", etiquettes=((0.85, "Plus clairs"), (1.15, "Plus sombres")),
            chiffre=True, onglet="image", se_voit=True, depend_de="couleurs"),
    Reglage("temperature", "Accio.Graphics", "Temperature",
            "Température des couleurs",
            "Une image plus chaude (vers l'orangé) ou plus froide (vers le bleu), sans changer sa clarté. "
            "Seulement avec « Couleurs retravaillées ».",
            choix=(0, -0.2, 0.2), zero="Neutre", etiquettes=((-0.2, "Plus froide"), (0.2, "Plus chaude")),
            chiffre=True, onglet="image", se_voit=True, depend_de="couleurs"),
    Reglage("noirs_releves", "Accio.Graphics", "Lift",
            "Noirs",
            "Éclaircit les parties les plus sombres : on y distingue plus de détails, au prix de noirs moins "
            "profonds. Seulement avec « Couleurs retravaillées ».",
            choix=(0, 0.03, 0.06), zero="Neutres", etiquettes=((0.03, "Un peu relevés"), (0.06, "Relevés")),
            chiffre=True, onglet="image", depend_de="couleurs"),
    Reglage("exposition", "Accio.Graphics", "Gain",
            "Exposition",
            "Toute l'image un peu plus claire ou plus sombre, blancs compris. Seulement avec « Couleurs "
            "retravaillées ».",
            choix=(1, 0.95, 1.05), zero="Neutre", etiquettes=((0.95, "Plus sombre"), (1.05, "Plus claire")),
            chiffre=True, onglet="image", depend_de="couleurs"),
    Reglage("teinte", "Accio.Graphics", "Tint",
            "Teinte vert-rose",
            "Déplace toute l'image vers le vert ou vers le rose, sans changer sa clarté. Seulement avec "
            "« Couleurs retravaillées ».",
            choix=(0, -0.5, 0.5), zero="Neutre", etiquettes=((-0.5, "Plus verte"), (0.5, "Plus rose")),
            chiffre=True, onglet="image", depend_de="couleurs"),
    Reglage("virage", "Accio.Graphics", "SplitTone",
            "Ombres bleutées, lumières dorées",
            "Teinte les ombres de bleu et les lumières d'or, comme au cinéma. Seulement avec « Couleurs "
            "retravaillées ».",
            choix=(0, 0.1, 0.25), zero="Aucun", etiquettes=((0.1, "Léger"), (0.25, "Marqué")),
            chiffre=True, onglet="image", depend_de="couleurs"),
    Reglage("retenue_jaune", "Accio.Graphics", "YellowRestraint",
            "Jaunes adoucis",
            "Tient les jaunes à l'écart de la vivacité et les calme un peu : un décor moins criard. "
            "Seulement avec « Couleurs retravaillées ».",
            choix=(0, 0.5, 1), zero="Aucun", etiquettes=((0.5, "Adoucis"), (1, "Très adoucis")),
            chiffre=True, onglet="image", depend_de="couleurs"),
    # HP5 et HP6, la retenue du vert menthe (ciel et lointain). `vert_relief` en rend une part au relief : à 0
    # (livré sur HP5), il n'a rien à rendre, d'où sa dépendance.
    Reglage("retenue_vert", "Accio.Graphics", "GreenRestraint",
            "Vert menthe du ciel",
            "Retire la brume vert menthe dont le jeu teinte le ciel et le lointain. Seulement avec « Couleurs "
            "retravaillées ».",
            choix=(0, 0.5, 1), zero="Gardé", etiquettes=((0.5, "Atténué"), (1, "Retiré")),
            chiffre=True, onglet="image", se_voit=True, depend_de="couleurs"),
    # HP6 : le voile vert du décor lointain. Éteint, les collines du parc sont nettes. Un
    # choix d'artiste du jeu : allumé par défaut, comme livré.
    Reglage("brouillard", "Accio.Game", "DistanceFog",
            "Brouillard lointain",
            "Le voile vert dans lequel le jeu noie le décor au loin. Éteint : collines et "
            "paysages nets et contrastés, la scène un peu plus sombre.",
            onglet="image", se_voit=True),
    # HP6 : notre retenue du vert (GreenRestraint=1) éteint la brume menthe du ciel mais
    # grise aussi les collines. Cette part n'en garde qu'une fraction sur le relief. Une clé
    # absente vaut 1 ; l'ini livré porte 0,4.
    Reglage("vert_relief", "Accio.Graphics", "GreenRestraintTerrain",
            "Vert des montagnes",
            "Rend leur herbe verte aux collines et aux montagnes, sans toucher au ciel.",
            choix=(1, 0.6, 0.4, 0.2, 0), zero="Gris",
            etiquettes=((0.6, "Légèrement vert"), (0.4, "Vert"), (0.2, "Très vert"),
                        (0, "Vert du jeu")), chiffre=True,
            onglet="image", se_voit=True, depend_de="retenue_vert"),
    # HP6, le ciel ([Accio.Graphics] SkyMode, SkyHour, SkyColor), relu dans la seconde,
    # partie en cours comprise. L'ini livré porte SkyMode=1 (bleu) ; une clé absente vaut 0.
    # En heure réelle ou choisie, le jeu passe à son propre moment : lumière, brume,
    # personnages.
    Reglage("ciel", "Accio.Graphics", "SkyMode",
            "Ciel",
            "« Bleu » remplace la brume vert menthe du jour par un ciel bleu. « Heure "
            "réelle » suit l'horloge de l'ordinateur : le jeu passe à sa propre nuit, son "
            "matin, son midi ou son coucher, lumière et personnages compris. Si une quête "
            "semble bloquée, revenir à « Bleu » rend au jeu son heure.",
            choix=(0, 1, 2, 3, 4), zero="D'origine",
            etiquettes=((1, "Bleu"), (2, "Heure réelle"), (3, "Heure choisie"),
                        (4, "Couleur choisie")),
            onglet="image", se_voit=True),
    Reglage("ciel_heure", "Accio.Graphics", "SkyHour",
            "Heure du ciel",
            "Le moment de la journée que montre le ciel avec « Heure choisie ».",
            choix=(12, 6.5, 9, 16, 19, 20.5, 23, 2), zero="Midi",
            etiquettes=((6.5, "Aube"), (9, "Matin"), (16, "Après-midi"), (19, "Couchant"),
                        (20.5, "Crépuscule"), (23, "Nuit"), (2, "Cœur de la nuit")),
            onglet="image", se_voit=True, depend_de="ciel", depend_de_valeur=3),
    Reglage("ciel_couleur", "Accio.Graphics", "SkyColor",
            "Couleur du ciel",
            "La teinte du ciel avec « Couleur choisie », plus claire vers l'horizon.",
            choix=tuple(v for v, _ in COULEURS_CIEL), zero="Bleu", noms_choix=COULEURS_CIEL,
            onglet="image", se_voit=True, depend_de="ciel", depend_de_valeur=4),
    Reglage("compteur_fps", "Accio.Overlay", "ShowFPS",
            "Compteur d'images (FPS)",
            "Affiche les images par seconde dans le coin choisi. En jeu, F10 le masque ou le "
            "remet.",
            defaut=False, onglet="perfs"),
    # Le même pour HP3, sous un AUTRE identifiant, comme `son_arriere_plan_hp3` : un launcher 1.3.0 masque la page
    # Image de HP3 dès qu'un réglage du correctif y est déclaré. Pas de `panneau_perfs` : le panneau de HP3 n'a que
    # le temps par image et le graphe.
    Reglage("compteur_fps_hp3", "Accio.Overlay", "ShowFPS",
            "Compteur d'images (FPS)",
            "Affiche les images par seconde dans le coin choisi. En jeu, F10 le masque ou le "
            "remet.",
            defaut=False, onglet="perfs"),
    Reglage("panneau_perfs", "Accio.Overlay", "",
            "Panneau de performances",
            "Temps par image et son graphe, processeur, carte graphique, mémoire vidéo et "
            "vive, latence. En jeu, F11 lance une mesure des performances et F11 à nouveau l'arrête ;"
            " elle est enregistrée dans le dossier « benchmarks » du jeu.",
            defaut=False, onglet="perfs", cout=(("CPU", 1),)),
    # Le coin du panneau, compteur et performances ensemble ([Accio.Overlay] Position) : les trois moteurs du
    # correctif le lisent depuis 2026-09-25, HP3 compris, sous le même identifiant. Pas de `depend_de` : F10
    # montre le panneau même sans ligne cochée. La boîte de la course passe au-delà s'ils partagent un coin.
    Reglage("coin_compteur", "Accio.Overlay", "Position",
            "Coin du compteur",
            "Le coin de l'image où s'affichent le compteur d'images et le panneau de performances.",
            choix=(1, 2, 3, 4), zero="En haut à gauche",
            etiquettes=((2, "En haut à droite"), (3, "En bas à gauche"), (4, "En bas à droite")),
            onglet="perfs"),
    Reglage("couleur_compteur", "Accio.Overlay", "Color",
            "Couleur du compteur",
            "La couleur des images par seconde, en tête du panneau.",
            choix=tuple(v for v, _ in COULEURS_COMPTEUR), zero="Or", noms_choix=COULEURS_COMPTEUR,
            onglet="perfs", correctif_min=(2, 6)),
    # HP6 : son menu de langue s'ouvre sur la langue de Windows, mais le jeu ne connaît
    # qu'une variante de chacune : un Windows en français de Belgique partait en ANGLAIS (le
    # menu se valide seul au bout de 15 s). HP4 et HP5 ne demandent rien à Windows.
    Reglage("langue_menu", "Accio.Game", "Language",
            "Langue au démarrage",
            "La langue sur laquelle s'ouvre le menu du jeu, qui la prend tout seul après "
            "quelques secondes. « Celle de Windows » corrige un défaut du jeu : un Windows en"
            " français de Belgique, de Suisse ou du Canada, ou en espagnol, le faisait "
            "démarrer en anglais.",
            choix=tuple(v for v, _ in LANGUES_MENU), zero="Celle de Windows",
            noms_choix=LANGUES_MENU, onglet="demarrage"),
    # HP6, [Accio.Hardcore] du correctif, relu dans la seconde qui suit l'écriture, partie
    # en cours comprise. Le premier choix (1) est le jeu tel que livré, comme une clé absente.
    Reglage("degats_recus", "Accio.Hardcore", "DamageTaken",
            "Dégâts reçus",
            "Multiplie les dégâts que Harry reçoit : à ×2, sa vie fond deux fois plus vite.",
            choix=(1, 0.5, 1.5, 2, 3, 5), zero="D'origine", format_choix="×{}", onglet="difficulte", beta=True),
    Reglage("degats_infliges", "Accio.Hardcore", "DamageDealt",
            "Dégâts des sorts de Harry",
            "Multiplie les dégâts des sorts de Harry : à ×0,5, les ennemis tiennent deux "
            "fois plus longtemps.",
            choix=(1, 1.5, 0.75, 0.5, 0.33, 0.25), zero="D'origine", format_choix="×{}", onglet="difficulte", beta=True),
    Reglage("reaction_ennemis", "Accio.Hardcore", "EnemyReaction",
            "Réaction des ennemis",
            "Les ennemis attendent moins entre deux attaques, esquivent et lancent Protego "
            "plus souvent. Vaut pour les ennemis rencontrés après le changement.",
            # ×5 (Hardcore) : 0,4 s entre deux attaques ; ×10, le plus haut que le correctif
            # accepte : 0,2 s, presque aucune marge.
            choix=(1, 1.5, 2, 3, 5, 10), zero="D'origine",
            etiquettes=((1.5, "Plus vifs"), (2, "Bien plus vifs"), (3, "Redoutables"),
                        (5, "Implacables"), (10, "Sans aucun répit")),
            onglet="difficulte", beta=True),
    # Le correctif répond « non » quand le jeu demande si Harry connaît ces sorts ; la
    # sauvegarde ne bouge pas, donc revenir au premier choix rend tout. Seulement des sorts
    # de duel : sans Stupéfix ni les sorts d'énigme, une partie pourrait ne plus avancer.
    # Valeurs en minuscules : `lire` compare ainsi. Aucun preset de difficulté n'y touche :
    # il peut bloquer la partie, c'est au joueur de le choisir.
    Reglage("sorts_retires", "Accio.Hardcore", "RemovedSpells",
            "Sorts retirés",
            "Peut bloquer votre partie : une leçon ou un défi qui demande un sort retiré ne "
            "peut plus se réussir. Rendez-le le temps du défi, sans quitter la partie. Harry "
            "ne peut plus lancer ces sorts de duel, même appris ; votre sauvegarde les garde, "
            "et revenir à « Aucun » les rend aussitôt.",
            choix=tuple(v for v, _ in SORTS_RETIRES), zero="Aucun", noms_choix=SORTS_RETIRES,
            onglet="difficulte", beta=True),
    # HP6, vie et régénération du joueur (correctif 2.3.0), relues dans la seconde. Les
    # adversaires n'y passent jamais. Pas de « vie des ennemis » : les dégâts de vos sorts
    # (`degats_infliges`) font déjà cela.
    Reglage("vie_joueur", "Accio.Hardcore", "PlayerHealth",
            "Vie de Harry",
            "Multiplie la vie maximale de Harry : à ×0,5, deux fois moins de coups suffisent. "
            "Sa vie du moment garde la même part.",
            choix=(1, 1.5, 0.75, 0.5, 0.25), zero="D'origine", format_choix="×{}", onglet="difficulte", beta=True),
    Reglage("regeneration", "Accio.Hardcore", "PlayerRegen",
            "Régénération",
            "La vitesse à laquelle la vie de Harry remonte toute seule après un coup. "
            "« Jamais » : elle ne remonte plus d'elle-même.",
            choix=(1, 0.5, 0), zero="D'origine",
            etiquettes=((0.5, "Deux fois plus lente"), (0, "Jamais")), onglet="difficulte", beta=True),
    # Invincible (correctif 2.3.0, 2026-10-30, Ludo : « pour les personnes qui ont
    # vraiment du mal ») : une clé à part et pas DamageTaken=0, qu'une valeur
    # illisible donnerait aussi. HP5 et HP6. Au catalogue après un essai en jeu.
    Reglage("invincible", "Accio.Hardcore", "Invincible",
            "Harry invincible",
            "Harry ne reçoit plus aucun dégât des ennemis : pour vivre l'histoire sans échouer. "
            "« Dégâts reçus » n'a alors plus d'effet.",
            defaut=False, onglet="difficulte", beta=True),
    # HP4, le seuil des créatures (correctif, 2026-11-08 ; `source/hardcore.cpp`) : combien de maléfices il faut, et
    # en combien de temps la jauge retombe. Relu au chargement d'un niveau. Au catalogue après un essai en jeu, avec
    # `degats_recus` et `degats_infliges` pour HP4 (chaque coup depuis le 2026-11-09) et une section [Accio.Hardcore] dans son ini.
    Reglage("sorts_par_creature", "Accio.Hardcore", "EnemyHits",
            "Résistance des créatures",
            "Multiplie le nombre de sorts qu'il faut pour ensorceler une créature. Sa vie dépend des « Dégâts des sorts de Harry ». Prend effet au prochain niveau.",
            choix=(1, 0.6, 1.5, 2, 3), zero="D'origine", format_choix="×{}", onglet="difficulte", beta=True),
    Reglage("jauge_creature", "Accio.Hardcore", "EnemyRecovery",
            "Temps pour enchaîner les sorts",
            "Le temps que met une créature à se remettre des sorts de Harry : plus il est court, plus il faut les enchaîner vite. Prend effet au prochain niveau.",
            choix=(1, 1.5, 0.7, 0.5), zero="D'origine", format_choix="×{}", onglet="difficulte", beta=True),
    # HP1 et HP2, Quidditch plus difficile (retours de joueurs) :
    # [Accio.Game] QuidditchDifficulty du winmm.ini (source/winmm/quidditch.h du
    # correctif), lu au démarrage du jeu seulement. Bêta tant qu'un match ne l'a pas vu.
    Reglage("quidditch", "Accio.Game", "QuidditchDifficulty",
            "Difficulté du Quidditch",
            "La barre du Vif d'or monte moins vite et redescend plus vite : il faut le "
            "suivre de plus près. Les coups font plus mal.",
            choix=(0, 1, 2), zero="D'origine",
            etiquettes=((1, "Difficile"), (2, "Expert")), onglet="difficulte", beta=True),
)}

# Curseurs gradués de l'onglet Image : (min, max, pas). Les `choix` du réglage restent ses paliers NOMMÉS ; toute
# valeur du pas entre les bornes s'écrit aussi. Bornes dans celles que le correctif accepte (Clamp de
# source/settings.cpp) : Sharpness, Contrast et GreenRestraintTerrain 0-1, TextureLODBias -3-3, NativeBloomStrength
# 0-100, SkyHour 0-24 ; Vibrance et Vignette ne sont pas bornées par le correctif.
CURSEURS: dict[str, tuple[float, float, float]] = {
    "nettete": (0, 0.6, 0.05),
    "vivacite": (0, 0.6, 0.05),
    "contraste": (0, 0.4, 0.05),
    "vignette": (0, 0.15, 0.01),
    "vert_relief": (0, 1, 0.05),
    "textures_lointaines": (-1.5, 0, 0.1),
    "force_halo": (0, 100, 5),
    # Les dosages de HP4-HP6, dans les bornes du correctif (settings.cpp) ; sans borne chez lui
    # (SSAOStrength, SSAORadius, BloomStrength, GodRaysStrength, Lift, Gain, Gamma), celles d'un goût sensé.
    "force_occlusion": (0.1, 1, 0.05),
    "portee_occlusion": (2, 12, 0.5),
    "intensite_halo": (0.05, 0.8, 0.05),
    "seuil_halo": (0.4, 0.95, 0.05),
    "force_rayons": (0.05, 1, 0.05),
    "longueur_rayons": (0.9, 0.99, 0.01),
    "tons_moyens": (0.7, 1.3, 0.05),
    "temperature": (-0.5, 0.5, 0.05),
    "noirs_releves": (0, 0.1, 0.01),
    "exposition": (0.8, 1.2, 0.05),
    "teinte": (-1, 1, 0.05),
    "virage": (0, 0.5, 0.05),
    "retenue_jaune": (0, 1, 0.05),
    "retenue_vert": (0, 1, 0.05),
    "ciel_heure": (0, 24, 0.25),
    # Le rendu D3D11 de HP1/HP2 (`qualite_rendu`) : SSRIntensity, 0,35 installé, ×0,5 encore sur un mur nu.
    "rendu_reflets_force": (0.1, 0.6, 0.05),
}

# Ce que fait le JEU livré, sans le correctif : le repère argent de l'onglet Image, à côté de la valeur
# Accio (ce que porte l'ini installé). Un réglage absent de la table n'a pas de valeur connue dans le jeu
# (filtrage, mode d'affichage : le jeu les choisit selon la carte), ou n'y a pas d'équivalent (l'heure et
# la couleur du ciel n'existent qu'avec le correctif) : la fiche le dit.
VALEURS_DU_JEU: dict[str, ValeurChoix | bool] = {
    "format_image": "0", "format_image_hp4": "4:3", "champ_vision": 0, "premier_plan": False, "plein_ecran": False,
    "lissage": False, "nettete": 0, "smaa": False, "anticrenelage": 0, "anticrenelage_transparence": False,
    "surechantillonnage": 1, "textures_lointaines": 0, "feuillage_lointain": False,
    "mipmaps_fins": False, "textures_hd": False, "occlusion": False, "ombres_nettes": 1,
    "ombres_douces": False, "ombres_floutees": 0, "particules_lointaines": 0, "decor_entier": 1, "halo": False,
    "force_halo": 100, "rayons": False, "couleurs": False, "vivacite": 0, "contraste": 0,
    "vignette": 0, "brouillard": True, "vert_relief": 0, "ciel": 0,
    "st_modernes": False, "st_bandes": 2,
    "modeles_detailles": 0, "camera_libre": False, "camera_orbite": False,
    "ombres_fines": 0, "halo_fin": 0, "petits_objets_lointains": 0, "horizon": 0,
    "tons_moyens": 1, "temperature": 0, "noirs_releves": 0, "exposition": 1, "teinte": 0, "virage": 0,
    "retenue_jaune": 0, "retenue_vert": 0,
}

# Les préréglages de « Qualité d'image » : (identifiant, nom, ce qu'il fait, valeurs).
# Seulement ce qui COÛTE : le goût (couleurs, brouillard, netteté) et l'expérimental
# (ombres) ne bougent pas. Le MSAA reste éteint partout : il exclut les ombres de contact.
PREREGLAGES = (
    ("legere", "Légère",
     "Pour un PC modeste ou un portable : effets de lumière éteints, contours lissés.",
     {"lissage": True, "smaa": False, "anticrenelage": 0, "anticrenelage_transparence": False,
      "surechantillonnage": 1, "filtrage": 4, "occlusion": False, "halo": False,
      "rayons": False, "feuillage_lointain": False, "decor_entier": 1}),
    ("equilibree", "Équilibrée",
     "Tous les effets de lumière, image à la taille de l'écran.",
     {"lissage": True, "smaa": False, "anticrenelage": 0, "anticrenelage_transparence": False,
      "surechantillonnage": 1, "filtrage": 16, "occlusion": True, "halo": True,
      "rayons": True, "feuillage_lointain": False, "decor_entier": 2}),
    ("maximale", "Maximale",
     "Tous les effets et l'image la plus fine, pour une carte graphique récente.",
     {"lissage": True, "smaa": True, "anticrenelage": 0, "anticrenelage_transparence": False,
      "surechantillonnage": 1.5, "filtrage": 16, "occlusion": True, "halo": True,
      "rayons": True, "feuillage_lointain": True, "decor_entier": 0}),
)
