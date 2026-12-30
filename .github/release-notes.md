<!-- Brouillon créé par le workflow « release ». Écrivez les nouveautés, puis « Publish release ».
     Ces lignes sont de l'INTERFACE : les launchers jusqu'à la 1.6.2 les affichent dans leur
     boîte de mise à jour (les suivants lisent `src/data/nouveautes.json`). Pas d'emoji dans les
     titres (Windows les rend en couleur, hors palette), et des phrases courtes — douze lignes au plus arrivent à l'écran. -->

## Nouveautés

- …

<!-- Le trait ci-dessous TERMINE les notes affichées dans le launcher :
     tout ce qui suit sert à lire la release sur GitHub et n'a rien à
     faire dans la boîte de mise à jour, qui explique déjà elle-même
     comment l'installation se fait. Ne pas le retirer. -->

---

## Télécharger

**Windows 10 et 11** — téléchargez **AccioLauncher.exe** ci-dessous et
lancez-le, aucune installation n'est nécessaire.

**Linux** — téléchargez
**AccioLauncher-x86_64.AppImage**, rendez-le exécutable (clic droit →
Propriétés, ou `chmod +x`) et lancez-le. Les jeux tournent par Proton (via
`umu-run`) ou Wine : voir
[Linux / Bazzite](https://github.com/ludvdber/AccioLauncher#linux--bazzite).
Essayée surtout sous Bazzite ; pas encore sur Steam Deck. Vos retours sont les
bienvenus sur le [Discord](https://discord.gg/TNwDQd7KGe).

Si vous avez déjà le launcher, il vous propose la mise à jour tout seul.

**Il faut posséder les jeux** — Accio ne distribue aucun jeu : il part de votre
copie légale et la corrige pour Windows 10, 11 et Linux.

**Analyse antivirus** — les deux fichiers sont envoyés à VirusTotal, qui les
passe dans des dizaines d'antivirus :
[AccioLauncher.exe](https://www.virustotal.com/gui/file/{SHA256}) ·
[AppImage Linux](https://www.virustotal.com/gui/file/{SHA256_LINUX}).
Un ou deux antivirus peuvent se tromper sur un programme récent et non signé.

**Soutenir le projet** — le launcher est gratuit et le restera. Un café sur
[Ko-fi](https://ko-fi.com/ludovic01) finance le travail sur le launcher et les
correctifs ; il ne paie aucun jeu et ne débloque rien.

<details>
<summary><b>Vérifier que le fichier est l'original</b></summary>

<br>

Empreinte SHA-256 de `AccioLauncher.exe` :

```
{SHA256}
```

Pour la calculer sous Windows : `Get-FileHash .\AccioLauncher.exe -Algorithm SHA256`.

Ce fichier a été construit par GitHub Actions à partir du tag `{TAG}`, et
porte une attestation de provenance signée. Pour la vérifier avec
[GitHub CLI](https://cli.github.com/) :

```
gh attestation verify AccioLauncher.exe --repo ludvdber/AccioLauncher
```

Empreinte SHA-256 de `AccioLauncher-x86_64.AppImage` :

```
{SHA256_LINUX}
```

Sous Linux : `sha256sum AccioLauncher-x86_64.AppImage`, puis
`gh attestation verify AccioLauncher-x86_64.AppImage --repo ludvdber/AccioLauncher`.

</details>

---

<sub>Code source et exécutable sous GNU GPL v3, avec
[termes additionnels](https://github.com/ludvdber/AccioLauncher/blob/{TAG}/ADDITIONAL-TERMS.md).
Composants tiers :
[THIRD-PARTY-NOTICES](https://github.com/ludvdber/AccioLauncher/blob/{TAG}/docs/THIRD-PARTY-NOTICES.md).</sub>
