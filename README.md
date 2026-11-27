# Studio NSPanel – application Home Assistant

[![Ajouter ce dépôt à Home Assistant](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Ftolrac%2Fha-addon-nspanel-studio)

Interface tactile complète pour le **Sonoff NSPanel**, configurée depuis Home Assistant : pages, grilles de tuiles, lumières, thermostats,
média, notifications, écran de veille, gestes, boutons physiques et mises à jour du firmware. Inspirée de
[NSPanel HAUI](https://github.com/happydasch/nspanel_haui) (licence MIT), réécrite comme **application Home Assistant autonome** avec un éditeur
dans la barre latérale, des thèmes de tuiles plus soignés et une interface en français.

> **État : version préliminaire (0.7).** Testée avec un faux Home Assistant et un faux panneau ; pas encore avec un panneau réel. Voir « Limites ».

## Principe

```text
Sonoff NSPanel (ESP32 + écran Nextion)  ⇄  API ESPHome  ⇄  Studio NSPanel (application HA)  ⇄  Home Assistant
```

- Le **panneau** exécute le firmware ESPHome et l'écran Nextion de NSPanel HAUI (non copiés ici : téléchargés depuis les versions du projet HAUI).
- L'**application** contient le cœur de NSPanel HAUI (pages, navigation, notifications, gestes), un lien WebSocket avec Home Assistant et l'éditeur.
- Aucun YAML à écrire : tout se règle dans l'éditeur.

## Ce que fait l'éditeur

| Zone | Contenu |
|---|---|
| Appareils | État de connexion, panneaux ESPHome détectés à ajouter en un clic |
| Panneaux | Grille de tuiles, lignes, horloge, météo, lumière, média, climat, volet, aspirateur, minuteur, alarme, QR code ; formulaires générés d'après le cœur HAUI |
| Réglages | Langue, thème, style de tuiles, écran et veille (luminosité, atténuation, extinction), boutons physiques, sons, gestes, planning horaire |
| Mises à jour | Versions du firmware et de l'écran, recherche, installation, choix d'une version, réparation de l'écran |
| Guide | Migration depuis le blueprint Blackymas (menu ⋮) |

**Style « Aqua Pro »** : une tuile allumée est claire, une tuile éteinte est sombre et douce. Les formes des tuiles sont figées dans le fichier de l'écran
Nextion ; seules les couleurs changent.

## Prérequis

- Home Assistant OS ou Supervised, architecture `aarch64` ou `amd64`.
- Un Sonoff NSPanel (modèle EU, 480×320) flashé avec le firmware HAUI et ajouté à l'intégration ESPHome de Home Assistant.
- Attention : flasher le firmware HAUI **remplace** le firmware actuel (par exemple celui du blueprint Blackymas). Sauvegarde l'ancien avant.
  Ne pas installer en même temps l'intégration NSPanel HAUI : Studio NSPanel la remplace.

## Installation

1. Bouton ci-dessus, ou Paramètres → Applications → Boutique des applications → ⋮ → **Dépôts** → `https://github.com/Tolrac/ha-addon-nspanel-studio`.
2. Installer **Studio NSPanel**, le démarrer, activer « Afficher dans la barre latérale » si besoin.

La migration depuis Blackymas est décrite dans [nspanel_studio/DOCS.md](nspanel_studio/DOCS.md) et dans l'éditeur (menu ⋮).

## Limites connues

- Pas encore essayée sur un panneau réel : le débit des commandes (envoyées par les services `esphome.*` de Home Assistant) et le rendu des tuiles restent à valider.
- L'aperçu de l'éditeur est approximatif (pas le rendu réel de l'écran Nextion).
- Les formes des tuiles et les polices dépendent du fichier `.tft` de HAUI ; changer les formes demande l'éditeur Nextion (Windows).

## Développement

`python dev/boot_test.py` (cœur et adaptateur, sans réseau) et `python dev/smoke_test.py` (serveur, faux Home Assistant et faux panneau). Dépendances :
`aiohttp pyyaml packaging python-dateutil requests pydantic`.

## Licence

[MIT](LICENSE). Le cœur de NSPanel HAUI (dossier `nspanel_studio/app/haui/`) est © 2024-2026 happydasch, licence MIT ([NOTICE.md](NOTICE.md)).
