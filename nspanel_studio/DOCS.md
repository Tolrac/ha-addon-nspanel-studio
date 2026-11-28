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
2. **Ajouter l'OTA par la page web au firmware actuel**, d'après la page officielle <https://esphome.io/components/ota/web_server/> (ESPHome 2025.7.0 ou plus
   récent : `web_server:` seul n'ajoute plus l'envoi de fichier, il faut la plateforme OTA `web_server`). ESPHome → *Edit* sur la carte du NSPanel, puis :

   - **`web_server:`** : garde-le (il est déjà dans ton `nspanel.yaml`, avec `port: 80`) et **ajoute une authentification** : sans elle, toute personne du réseau peut envoyer un
     firmware par cette page (la documentation le déconseille fortement). Ajoute `web_password: "ton-mot-de-passe"` dans les *Secrets* d'ESPHome, puis :

     ```yaml
     web_server:
       port: 80
       auth:
         username: admin
         password: !secret web_password
     ```

   - **`ota:`** : transforme le bloc en **liste** et ajoute la plateforme. Un bloc écrit sous forme simple :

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

     (un seul `ota:` : ESPHome refuse une clé en double.)
   - *Save* → *Install* → *Wirelessly*, et attends le redémarrage du panneau.
3. **Envoyer le fichier** (d'après la même page) :
   1. ouvre `http://<adresse-IP-du-panneau>/` ou `http://nspanel.local/` dans un navigateur, et saisis l'identifiant et le mot de passe `auth` ;
   2. descends jusqu'à la section **OTA Update** ;
   3. *Choose File* → `nspanel_haui_ota.bin` (c'est un fichier OTA ; ESPHome demande `firmware.bin` ou `firmware.ota.bin`, jamais un fichier *factory* : n'utilise pas `nspanel_haui.bin`) ;
   4. *Update* : l'interface peut ne plus répondre pendant l'envoi, c'est normal ; le panneau redémarre tout seul sur le nouveau firmware. Ne coupe pas l'alimentation (1 à 2 minutes).

   Si le formulaire **OTA Update** n'apparaît pas : vérifie que l'installation *Wirelessly* s'est bien terminée et que ESPHome est en 2025.7.0 ou plus. La documentation ne dit rien de
   `version: 1` sous `web_server:` ; essaie sans cette ligne si rien n'apparaît.

### Après le flash (les deux voies)

4. **Réseau** : le firmware HAUI ne contient pas ton Wi-Fi, donc le panneau crée son propre réseau, **ouvert (sans mot de passe)**, nommé `nspanel-haui-` suivi des 6 derniers
   caractères de son adresse MAC (par exemple `nspanel-haui-a1b2c3`). Avec un téléphone ou un PC :
   1. connecte-toi à ce réseau (si le téléphone dit « pas d'Internet », choisis de **rester connecté**) ;
   2. une page de connexion s'ouvre toute seule (portail captif). Sinon, ouvre `http://192.168.4.1` dans un navigateur ;
   3. choisis **ton Wi-Fi** dans la liste, saisis son mot de passe, puis valide (*Save*) ;
   4. le panneau redémarre et rejoint ton réseau : le réseau `nspanel-haui-…` disparaît, c'est normal. Il garde ces réglages lors des mises à jour.

   Le réseau `nspanel-haui-…` n'apparaît pas ? Attends 1 à 2 minutes après l'envoi du firmware. S'il n'apparaît toujours pas, regarde si le panneau est revenu sur ton Wi-Fi (ESPHome → nouvel appareil `nspanel-haui-…`). Sinon, il faudra le flasher par câble.
5. **Supprime d'abord l'ancienne entrée ESPHome (Blackymas)** dans Paramètres → Appareils et services → ESPHome, et l'automatisation du blueprint. Sinon Home Assistant
   rattache le nouveau panneau à cette entrée (même adresse MAC) : ses entités restent indisponibles et aucun service HAUI n'apparaît.
6. **ESPHome** : ajoute le panneau à l'intégration ESPHome (adresse IP du panneau ou `nspanel-haui-xxxxxx.local`). Si la clé de chiffrement est demandée, c'est la clé publique de l'image
   universelle : `TlNwYW5lbC1IQVVJLXVuaXZlcnNhbC1rZXktMDAwMDE=` (tout le monde la connaît : elle permet des installations sans fil).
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
