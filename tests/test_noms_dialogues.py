"""Le nom de celui qui parle devant ses sous-titres (HP1 à HP3, issue #67)."""

import pytest

from src.core import noms_dialogues as n
from src.core import sous_titres
from src.core.config import Config
from src.core.game_data import load_catalog

# Une ligne de chaque forme, inventée : les textes des jeux ne sont pas dans le dépôt.
HP1 = ("[all]\r\n124Hagrid5=Bravo !\r\nBlankRon2=Viens !\r\nStoryBook6=Il était une fois.\r\n"
       "146Herm_RonDS3=Attention !\r\nstudent_girl_new_4=\r\n")
HP1_NOMS = ("[all]\r\n124Hagrid5=Hagrid : Bravo !\r\nBlankRon2=Ron : Viens !\r\nStoryBook6=Il était une fois.\r\n"
            "146Herm_RonDS3=Attention !\r\nstudent_girl_new_4=\r\n")
HP2 = '[All]\r\nPC_Snp_A_1=[Mad]Vous !\r\nPC_Nar_A_1=[Normal]Le soir.\r\nPC_Emo_A=[Normal]  \r\nPC_Ron_A_2="Ça va ?"\r\n'


def test_le_nom_vient_de_la_replique():
    assert n.transformer("hp1", HP1, "fr", True) == HP1_NOMS
    assert n.transformer("hp2", HP2, "fr", True) == HP2.replace("]Vous", "]Rogue : Vous").replace('"Ça', '"Ron : Ça')
    assert n.transformer("hp3", "pc_sna_x_1=[_Calm]Go!\r\n", "en", True) == "pc_sna_x_1=[_Calm]Snape: Go!\r\n"


@pytest.mark.parametrize("jeu, texte", [("hp1", HP1), ("hp2", HP2)])
def test_poser_deux_fois_ne_double_rien_et_retirer_rend_l_original(jeu, texte):
    avec = n.transformer(jeu, texte, "fr", True)
    assert n.transformer(jeu, avec, "fr", True) == avec
    assert n.transformer(jeu, avec, "fr", False) == texte


@pytest.fixture
def hp3(tmp_path):
    systeme = tmp_path / "HP3" / "system"
    systeme.mkdir(parents=True)
    octets = {"HpDialog.Fre": "\ufeff[all]\r\npc_her_a_1=[Joy]Œuf !\r\n".encode("utf-16-le"),
              "HpDialog.Ger": "\ufeff[all]\r\npc_her_a_1=[Joy]Ei!\r\n".encode("utf-16-le"),
              "HGame.Fre": b"pc_her_a_1=autre fichier\r\n"}
    for nom, contenu in octets.items():
        (systeme / nom).write_bytes(contenu)
    return next(g for g in load_catalog().games if g.id == "hp3"), Config(install_path=tmp_path), systeme, octets


def test_seuls_les_dialogues_des_langues_connues_changent_et_reviennent(hp3):
    game, config, systeme, octets = hp3
    config.noms_dialogues["hp3"] = True
    assert sous_titres.appliquer(game, config) == 1
    assert (systeme / "HpDialog.Fre").read_bytes().decode("utf-16") == "[all]\r\npc_her_a_1=[Joy]Hermione : Œuf !\r\n"
    assert sous_titres.appliquer(game, config) == 0, "rien à réécrire au lancement suivant"
    config.noms_dialogues["hp3"] = False
    assert sous_titres.appliquer(game, config) == 1
    assert {f.name: f.read_bytes() for f in systeme.iterdir()} == octets


def test_jamais_regle_aucun_fichier_n_est_touche(hp3):
    game, config, systeme, octets = hp3
    assert sous_titres.appliquer(game, config) == 0
    assert {f.name: f.read_bytes() for f in systeme.iterdir()} == octets


@pytest.mark.parametrize("langue, avant, apres", [
    ("fr", "[Fear]Cours !", "[Fear]Ron (peur) : Cours !"),
    ("en", "[Mad]Stop!", "[Mad]Ron (angry): Stop!"),
    ("es", "[_Calm]Vamos.", "[_Calm]Ron: Vamos."),
])
def test_le_ton_suit_le_nom_sauf_neutre(langue, avant, apres):
    avant, apres = f"pc_ron_a_1={avant}\r\n", f"pc_ron_a_1={apres}\r\n"
    avec = n.transformer("hp3", avant, langue, True, True)
    assert avec == apres
    assert n.transformer("hp3", avec, langue, True, True) == avec
    nom_seul = n.transformer("hp3", avec, langue, True)
    assert "(" not in nom_seul and n.transformer("hp3", nom_seul, langue, True, True) == avec
    assert n.transformer("hp3", avec, langue, False) == avant
