# Palette de la feuille de style principale.
# Pas de constante pour le vert : il a DEUX sens (la marque du bouton JOUER, le
# « succès / installé »), qui n'ont pas à rester égaux.
COLOR_BG_PRIMARY = "#060611"
COLOR_BG_CARD = "#0f1528"
COLOR_ACCENT_GOLD = "#d6a72c"
COLOR_ACCENT_GOLD_LIGHT = "#f0d060"
COLOR_ACCENT_GOLD_DARK = "#9a7209"
COLOR_ACCENT_RED = "#c0392b"
COLOR_TEXT = "#eaeaea"
COLOR_TEXT_SECONDARY = "#8a8aaa"
COLOR_BORDER = "#1a2744"

# Un CHOIX parmi plusieurs (la langue du jeu). Le rond natif de Windows se
# remplit de sombre quand il est coché : invisible sur le bleu nuit. Chaque
# réponse est une rangée cadrée, la retenue s'allume en or.
# Aucune propriété de police dans un pseudo-état (règle 49).
RADIO_STYLE = """
QRadioButton {
    color: #e8e8f0; background: transparent;
    spacing: 10px; padding: 6px 10px;
    border: 1px solid rgba(255, 255, 255, 0.10); border-radius: 6px;
}
QRadioButton:hover { border-color: rgba(214, 167, 44, 0.55); }
QRadioButton:checked {
    color: #f0d060; background: rgba(214, 167, 44, 0.14);
    border-color: rgba(214, 167, 44, 0.80);
}
QRadioButton::indicator {
    width: 12px; height: 12px; border-radius: 8px;
    border: 2px solid #8a8aaa; background: transparent;
}
QRadioButton::indicator:checked {
    border-color: #d6a72c;
    background: qradialgradient(cx: 0.5, cy: 0.5, radius: 0.5, fx: 0.5, fy: 0.5,
        stop: 0 #d6a72c, stop: 0.55 #d6a72c, stop: 0.62 rgba(0, 0, 0, 0));
}
"""

MAIN_STYLE = f"""
QMainWindow {{
    background-color: #1a2744;
}}

QWidget#centralContainer {{
    background-color: {COLOR_BG_PRIMARY};
}}

/* ---------- Menus (contextuels, icône de notification) ---------- */

QMenu {{
    background-color: {COLOR_BG_CARD};
    color: {COLOR_TEXT};
    border: 1px solid {COLOR_BORDER};
    padding: 4px;
}}

QMenu::item {{
    padding: 6px 24px;
    border-radius: 4px;
}}

QMenu::item:selected {{
    background-color: {COLOR_BORDER};
}}

QMenu::separator {{
    height: 1px;
    background-color: {COLOR_BORDER};
    margin: 4px 8px;
}}

/* ---------- Barre de statut ---------- */

QStatusBar {{
    background-color: {COLOR_BG_PRIMARY};
    color: {COLOR_TEXT_SECONDARY};
    font-size: 12px;
    border-top: 1px solid rgba(255, 255, 255, 0.04);
}}

QStatusBar::item {{
    border: none;
}}

/* ---------- Zone carrousel ---------- */

QWidget#carouselBar {{
    background: transparent;
    border: none;
}}

/* ---------- Boutons d'action (zone centrale) ---------- */

/* btnImport et btnPlay sont peints par GlowButton.paintEvent */

QPushButton#btnCancel {{
    background-color: {COLOR_ACCENT_RED};
    color: #ffffff;
    font-size: 12px;
    font-weight: bold;
    border: none;
    border-radius: 6px;
    padding: 8px 16px;
}}

QPushButton#btnCancel:hover {{
    background-color: #e74c3c;
}}

/* ---------- Barre de progression ---------- */

QProgressBar {{
    border: 1px solid {COLOR_BORDER};
    border-radius: 8px;
    background-color: rgba(6, 6, 17, 0.6);
    text-align: center;
    color: {COLOR_TEXT};
    font-size: 12px;
    font-weight: bold;
    min-height: 30px;
    max-width: 400px;
}}

QProgressBar::chunk {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 {COLOR_ACCENT_GOLD_DARK}, stop:1 {COLOR_ACCENT_GOLD_LIGHT});
    border-radius: 7px;
}}

/* ---------- Labels zone détail ---------- */

QLabel#gameTitle {{
    font-size: 36px;
    font-weight: 900;
    color: {COLOR_TEXT};
    letter-spacing: 1px;
}}

QLabel#gameMeta {{
    font-size: 14px;
    color: {COLOR_TEXT_SECONDARY};
    letter-spacing: 1px;
}}

QLabel#gameDescription {{
    font-size: 15px;
    color: rgba(176, 176, 200, 0.75);
    line-height: 1.5;
}}

/* ---------- Dialogues thématisés (QMessageBox) ----------
   Les dialogues parentés à la fenêtre héritent de cette feuille. */

QMessageBox {{
    background-color: #0d0d1a;
}}

QMessageBox QLabel {{
    color: {COLOR_TEXT};
    font-size: 13px;
    background: transparent;
}}

/* JAMAIS de `min-width` ici : Qt en fait un `setMinimumWidth()` qui REMPLACE le
   minimum calculé d'après le texte, et la boîte se dimensionne sur ce minimum :
   un libellé long sort du cadre. Le confort d'un bouton court se règle par le
   `padding`, qui s'AJOUTE au texte. */
QMessageBox QPushButton {{
    background-color: #16213e;
    color: {COLOR_TEXT};
    border: 1px solid #2c3e6b;
    border-radius: 6px;
    padding: 7px 22px;
    font-size: 13px;
}}

QMessageBox QPushButton:hover {{
    border-color: {COLOR_ACCENT_GOLD};
    color: {COLOR_ACCENT_GOLD_LIGHT};
}}

/* JAMAIS de propriété de POLICE dans un pseudo-état (`:default`, `:hover`…).
   Qt calcule la taille du bouton avec la police de la règle de BASE et
   n'applique le gras qu'au dessin : un libellé long est coupé. L'or suffit à
   désigner le bouton. */
QMessageBox QPushButton:default {{
    background-color: rgba(214, 167, 44, 0.18);
    border-color: rgba(214, 167, 44, 0.55);
    color: {COLOR_ACCENT_GOLD_LIGHT};
}}

QToolTip {{
    background-color: #0d0d1a;
    color: {COLOR_TEXT};
    border: 1px solid rgba(214, 167, 44, 0.45);
    border-radius: 4px;
    padding: 4px 8px;
    font-size: 12px;
}}
"""
