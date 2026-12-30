"""Un disque dur lit un fichier à la fois, un SSD plusieurs."""

import os
import sys

import pytest

from src.core import disque_tournant, import_copie


@pytest.mark.parametrize("penalite, trim, attendu", [
    (True, None, True), (False, False, False), (False, True, False),
    (None, False, True), (None, True, False), (None, None, False)])
def test_verdict_de_windows(penalite, trim, attendu):
    assert disque_tournant._verdict(penalite, trim) is attendu


def test_le_vrai_disque_repond_sans_lever(tmp_path):
    assert disque_tournant.tournant(tmp_path) in (True, False)
    assert disque_tournant.tournant(tmp_path / "absent" / "x") in (True, False)


def test_un_systeme_muet_compte_pour_un_ssd(tmp_path, monkeypatch):
    def refuse(_chemin):
        raise OSError("refusé")
    monkeypatch.setattr(disque_tournant, "_windows" if sys.platform == "win32" else "_linux", refuse)
    assert disque_tournant.tournant(tmp_path) is False


@pytest.mark.skipif(sys.platform == "win32", reason="numéros de périphérique : Linux")
@pytest.mark.parametrize("partition", [False, True])
@pytest.mark.parametrize("valeur, attendu", [("1\n", True), ("0\n", False), (None, False)])
def test_linux_lit_le_disque_ou_celui_de_la_partition(tmp_path, partition, valeur, attendu):
    disque = tmp_path / "sda"
    (disque / "queue").mkdir(parents=True)
    if valeur is not None:
        (disque / "queue" / "rotational").write_text(valeur, encoding="ascii")
    lu = disque / "sda1" if partition else disque
    lu.mkdir(exist_ok=True)
    numero = os.stat(tmp_path).st_dev
    (tmp_path / f"{os.major(numero)}:{os.minor(numero)}").symlink_to(lu)
    assert disque_tournant._linux(tmp_path, tmp_path) is attendu


@pytest.mark.parametrize("a_plateaux, fils", [(True, 1), (False, 0)])
def test_l_import_adapte_ses_fils_et_rend_les_memes_empreintes(tmp_path, monkeypatch, a_plateaux, fils):
    demandes = []
    vrai = import_copie.accio_lecteurs.Empreintes

    def espion(chemins, n):
        demandes.append(n)
        return vrai(chemins, n)
    monkeypatch.setattr(import_copie.accio_lecteurs, "Empreintes", espion)
    monkeypatch.setattr(disque_tournant, "tournant", lambda _c: a_plateaux)
    fichiers = []
    for i in range(5):
        fichiers.append(tmp_path / f"{i}.bin")
        fichiers[-1].write_bytes(bytes([i]) * 1000 * i)
    assert import_copie.empreintes(fichiers) == [import_copie._sha(iter((f.read_bytes(),))) for f in fichiers]
    assert demandes == [fils]
    assert import_copie.empreintes([]) == []


class _Noyau:
    """Un faux kernel32 : `penalite` et `trim` sont les réponses, None quand le disque ne répond pas."""

    def __init__(self, penalite, trim, ouvre=True):
        self.reponses, self.ouvre, self.ouvertures, self.fermes = {7: penalite, 8: trim}, ouvre, [], []

        def creer(*args):
            self.ouvertures.append(args)
            return 42 if self.ouvre else None

        def demander(volume, code, question, _t, reponse, _n, lus, _o):
            valeur = self.reponses[question[0]]
            if (volume, code) != (42, 0x002D1400) or valeur is None:
                return 0
            reponse[8], lus._obj.value = valeur, 12
            return 1

        def fermer(volume):
            self.fermes.append(volume)

        self.CreateFileW, self.DeviceIoControl, self.CloseHandle = creer, demander, fermer


@pytest.mark.skipif(sys.platform != "win32", reason="kernel32 : Windows")
@pytest.mark.parametrize("penalite, trim, attendu", [
    (True, True, True), (False, False, False), (None, False, True), (None, True, False), (None, None, False)])
def test_windows_pose_ses_deux_questions_au_volume(tmp_path, monkeypatch, penalite, trim, attendu):
    import ctypes
    noyau = _Noyau(penalite, trim)
    monkeypatch.setattr(ctypes, "WinDLL", lambda *_a, **_k: noyau)
    assert disque_tournant.tournant(tmp_path) is attendu
    lettre = os.path.splitdrive(os.path.realpath(tmp_path))[0]
    assert noyau.ouvertures == [(rf"\\.\{lettre}", 0, 3, None, 3, 0, None)]      # aucun droit demandé
    assert noyau.fermes == [42]


@pytest.mark.skipif(sys.platform != "win32", reason="kernel32 : Windows")
def test_windows_un_volume_refuse_ou_un_partage_comptent_pour_un_ssd(tmp_path, monkeypatch):
    import ctypes
    noyau = _Noyau(True, False, ouvre=False)
    monkeypatch.setattr(ctypes, "WinDLL", lambda *_a, **_k: noyau)
    assert disque_tournant.tournant(tmp_path) is False and noyau.ouvertures and not noyau.fermes
    noyau = _Noyau(True, False)
    monkeypatch.setattr(os.path, "realpath", lambda _c: r"\\serveur\partage\x")
    assert disque_tournant.tournant(tmp_path) is False and not noyau.ouvertures
