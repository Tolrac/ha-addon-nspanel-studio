# Studio NSPanel

Interface tactile complète pour le Sonoff NSPanel, configurée depuis la barre latérale de Home Assistant.

> Version 0.1.0 : fondations. L'éditeur et le rendu des pages arrivent dans les versions suivantes.

## Installation

1. Paramètres → Applications → Boutique des applications → ⋮ → **Dépôts**, ajouter
   `https://github.com/Tolrac/ha-addon-nspanel-studio`.
2. Installer **Studio NSPanel**, puis le démarrer. Le lien « NSPanel » apparaît dans la barre latérale.

## Prérequis

- Un Sonoff NSPanel EU flashé avec le firmware NSPanel HAUI et ajouté à Home Assistant par l'intégration ESPHome.
- Flasher le firmware HAUI remplace le firmware actuel du panneau : sauvegarde l'ancien avant.

## Migrer un NSPanel du blueprint Blackymas vers NSPanel HAUI (firmware v0.5.8)

Le panneau doit recevoir le firmware de NSPanel HAUI. Deux fichiers existent dans les versions du projet
(<https://github.com/happydasch/nspanel_haui/releases>) :

| Fichier | Usage |
|---|---|
| `nspanel_haui.bin` (≈ 1,1 Mo, « factory ») | Premier flash **par câble** USB-UART : contient le chargeur de démarrage et la table de partitions. Méthode officielle. |
| `nspanel_haui_ota.bin` (≈ 1,0 Mo, « OTA ») | Application seule, à envoyer **par Wi-Fi** à un ESP32 qui a déjà un firmware ESPHome. Attention au nom : `_ota.bin` avec un tiret bas, et non `.ota.bin`. |

**Avant de commencer** : garde un adaptateur USB-UART à portée de main. La voie Wi-Fi n'est pas décrite dans la documentation de HAUI ; si le panneau ne
redémarre pas correctement, seul le flash par câble le récupère. Note aussi la configuration actuelle (ESPHome du panneau, blueprint « NsPanel
Configuration ») : le flash remplace le firmware de Blackymas.

### Voie Wi-Fi (sans câble)

1. **Télécharger** `nspanel_haui_ota.bin` dans la section *Assets* de la version v0.5.8.
2. **Activer l'envoi de fichier par la page web du firmware actuel.** Depuis ESPHome 2025.7.0, `web_server:` seul n'ajoute plus le formulaire « OTA Update » : il faut
   **aussi** la plateforme OTA `web_server` (<https://esphome.io/components/ota/web_server/>). ESPHome → *Edit* sur la carte du NSPanel, puis :

   - garde `web_server:` (il peut déjà y être, comme dans `nspanel.yaml` : `port: 80`, `version: 1`) ;
   - **transforme le bloc `ota:` en liste** et ajoute la plateforme. Un bloc existant écrit sous forme simple :

     ```yaml
     ota:
       platform: esphome
       password: !secret ota_password
     ```

     devient :

     ```yaml
     ota:
       - platform: esphome
         password: !secret ota_password
       - platform: web_server
     ```

     (s'il n'y a pas de bloc `ota:`, écris seulement `ota:` puis `  - platform: web_server`). Ne crée pas un deuxième `ota:` : ESPHome refuse une clé en double.
   - *Save* → *Install* → *Wirelessly*. Une fois le panneau redémarré, ouvre son adresse IP dans un navigateur : le formulaire **OTA Update** apparaît.
   - Si le formulaire n'apparaît toujours pas avec `version: 1`, retire cette ligne (l'interface par défaut est plus récente) puis réinstalle.

   Sans `auth:` sous `web_server:`, toute personne du réseau peut envoyer un firmware par cette page : fais la migration sans attendre, puis retire `web_server` et sa plateforme OTA
   (le firmware HAUI les remplace).
3. **Envoyer le fichier** : section *OTA Update* de cette page web → choisir `nspanel_haui_ota.bin` → *Update*. Attendre 1 à 2 minutes sans couper le courant.

### Après le flash (les deux voies)

4. **Réseau** : connecte-toi au Wi-Fi temporaire `nspanel-haui-xxxxxx` créé par le panneau et saisis ton Wi-Fi. Il redémarre sur ton réseau et garde ces
   réglages lors des mises à jour.
5. **ESPHome** : ajoute le panneau à l'intégration ESPHome de Home Assistant. Si la clé de chiffrement est demandée, c'est la clé publique de l'image
   universelle : `TlNwYW5lbC1IQVVJLXVuaXZlcnNhbC1rZXktMDAwMDE=` (tout le monde la connaît : elle permet des installations sans fil).
6. **Nettoyage** (seulement quand le nouveau panneau fonctionne) : supprime l'ancien appareil Blackymas dans ESPHome et l'automatisation du blueprint.
7. **Studio NSPanel remplace l'intégration NSPanel HAUI** : n'installe pas `happydasch/nspanel_haui`, sinon deux applications piloteraient le même panneau.
   Ouvre *Studio NSPanel*, ajoute le panneau sous « Panneaux détectés », puis crée ses panneaux.
8. **Écran** : environ une minute après la connexion, Studio installe le fichier d'affichage (TFT) proposé par la version (1.1.0 pour v0.5.8, ≈ 11,5 Mo).
   Suis l'avancement dans l'onglet *Mises à jour* ; ne coupe pas l'alimentation (plusieurs minutes).

La documentation officielle de HAUI décrit seulement le flash par câble : <https://happydasch.github.io/nspanel_haui/user/install/>.

## Options

| Option | Description | Défaut |
|---|---|---|
| `log_level` | Niveau des journaux de l'application. | `info` |

## Licence et crédits

MIT. Le cœur de l'application vient de NSPanel HAUI (© happydasch, MIT) : voir `NOTICE.md` du dépôt.
