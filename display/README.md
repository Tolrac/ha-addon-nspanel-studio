# TFT « tuiles arrondies » (expérimental)

`nspanel_haui_rounded.tft` est le TFT officiel de NSPanel HAUI 1.1.0 (paysage, écran EU) dont la page **grille** est redessinée :
tuiles à bords arrondis, icône en haut à gauche, pourcentage en haut à droite, nom et état en bas.

- À installer **par adresse** depuis l'onglet *Mises à jour* de l'appareil (« Display (TFT) », champ adresse) :
  `https://raw.githubusercontent.com/Tolrac/ha-addon-nspanel-studio/main/display/nspanel_haui_rounded.tft`
  Studio reconnaît ce fichier et active alors le dessin arrondi de la page grille pour cet appareil.
- Pour revenir au TFT de base : installer une version officielle (ou *Réparer l'écran*) ; Studio redevient « tuiles unies ».
- Seuls les thèmes **sombre**, **clair** et **Aqua Pro** ont des tuiles arrondies (une image par couple fond de page / couleur de tuile) ;
  un autre thème garde des tuiles unies.

## Reconstruire le fichier

Outils : [nxwright](https://github.com/nixiewright/nxwright) 0.5.6 (`pip install`), Pillow, et les fichiers `nextion/` de NSPanel HAUI v0.5.8.

```
nxwright extract nspanel_haui.HMI base
python -I display/build_tiles.py base tuiles display/plaques.json
cp display/plaques.json nspanel_studio/app/haui/mapping/tile_plates.json
nxwright compile tuiles nspanel_haui_rounded.tft --firmware nspanel_haui.tft
```

`build_tiles.py` ajoute les images de plaques (rangs 16 et suivants), place les nouveaux textes `gNState` et `gNPct` (rangs 38 et suivants de la page
grille) et règle les boutons de tuile en mode image. `tile_plates.json` donne à la page grille (`haui/page/grid.py`) le rang de l'image
pour chaque couple (fond, tuile). Le firmware du TFT vient du TFT officiel : nxwright ne le télécharge pas.
