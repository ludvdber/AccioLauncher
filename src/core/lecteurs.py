"""Les lecteurs de CD et DVD où un disque est présent, pour l'import « Apportez votre copie » (1.6).

Demander son nom à un disque qui vient d'être inséré peut prendre plusieurs secondes (il se met en rotation) : à
appeler hors du fil de l'interface (`ChercheDisque`)."""

import os
import sys
from dataclasses import dataclass
from pathlib import Path

from PyQt6.QtCore import QObject, QStorageInfo, QThread, pyqtSignal

_LECTEUR_OPTIQUE = 5                             # DRIVE_CDROM de GetDriveTypeW
_SYSTEMES_DE_DISQUE = (b"iso9660", b"udf")      # Linux : ce que le noyau monte depuis un CD ou un DVD


@dataclass(frozen=True)
class Disque:
    racine: Path
    nom: str          # le nom de volume gravé (« HPPoA »)


def disques() -> list[Disque]:
    """Les disques présents, dans l'ordre des lecteurs."""
    if sys.platform == "win32":
        import ctypes
        kernel = ctypes.windll.kernel32
        racines = [r for r in os.listdrives() if kernel.GetDriveTypeW(r) == _LECTEUR_OPTIQUE]
        volumes = [QStorageInfo(r) for r in racines]
    else:
        volumes = [v for v in QStorageInfo.mountedVolumes() if bytes(v.fileSystemType().data()) in _SYSTEMES_DE_DISQUE]
    return [Disque(Path(v.rootPath()), v.name()) for v in volumes if v.isValid() and v.isReady()]


class ChercheDisque(QThread):
    result = pyqtSignal(object)          # list[Disque]

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)

    def run(self) -> None:
        self.result.emit(disques())
