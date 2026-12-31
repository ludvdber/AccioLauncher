# Packs de textures (HP5, HP6)

*[English below](#texture-packs-hp5-hp6)*

Le launcher installe le pack de votre choix : réglages du jeu, onglet Image, « Qualité », « Pack de textures ».
Il accepte un zip ou un dossier. Il n'en fournit aucun.

## Faire le vôtre

1. **Sortir les textures du jeu.** Dans `d3d9.ini`, à côté de l'exécutable du jeu, sous `[Accio.Graphics]`, ajoutez
   `TextureDump=1`. Jouez : chaque texture affichée est enregistrée dans le dossier `accio_textures`. Remettez ensuite
   `TextureDump=0`, car le jeu tourne plus lentement pendant ce temps.
2. **Retoucher.** Ouvrez les fichiers `.dds` avec un logiciel de dessin qui les lit (paint.net, GIMP). Vous pouvez les
   agrandir, deux ou quatre fois par exemple, en gardant les mêmes proportions, jusqu'à 8192 pixels de côté.
3. **Enregistrer.** Gardez le format d'origine du fichier, ou choisissez RGBA 32 bits sans compression.
4. **Nommer.** Le nom doit finir comme celui du fichier d'origine : un tiret bas, seize caractères, puis `.dds`. C'est ainsi
   que le correctif reconnaît la texture. Le début est libre : `mur_du_hall_0123456789abcdef.dds`.
5. **Emballer.** Mettez vos fichiers dans un zip. Les sous-dossiers sont permis.

Si une texture ne change pas, le journal `d3d9_accio.log`, à côté du jeu, dit pourquoi (lignes « Textures: »).

Ne partagez que des textures que vous avez faites, ou que vous avez le droit de partager.

---

# Texture packs (HP5, HP6)

The launcher installs the pack you choose: game settings, Graphics tab, “Quality”, “Texture pack”. It accepts a zip file
or a folder. It does not provide any.

## Make your own

1. **Get the game's textures.** In `d3d9.ini`, next to the game's executable, under `[Accio.Graphics]`, add
   `TextureDump=1`. Play: every texture shown is saved in the `accio_textures` folder. Then set `TextureDump=0` again,
   because the game runs slower meanwhile.
2. **Edit.** Open the `.dds` files with an image editor that reads them (paint.net, GIMP). You can enlarge them, two or
   four times for example, keeping the same proportions, up to 8192 pixels per side.
3. **Save.** Keep the file's original format, or choose uncompressed 32-bit RGBA.
4. **Name.** The name must end like the original file's: an underscore, sixteen characters, then `.dds`. That is how the fix
   recognises the texture. The beginning is up to you: `hall_wall_0123456789abcdef.dds`.
5. **Pack.** Put your files in a zip. Subfolders are fine.

If a texture does not change, the `d3d9_accio.log` file next to the game says why (lines starting with “Textures:”).

Only share textures you made, or that you have the right to share.
