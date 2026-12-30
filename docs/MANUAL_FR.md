# Manuel d'utilisation — Centre de Contrôle macOS pour Waybar

Version **1.8.6**

---

## 1. Interactions depuis la barre Waybar

| Action | Effet |
|---|---|
| **Clic gauche** | Ouvre ou ferme le Centre de Contrôle (bascule instantanée) |
| **Clic droit** | Ouvre directement l’onglet **`⚙ Config`** |
| **Molette haut / bas** | Règle le **Volume** (ou la **Luminosité**, configurable dans `Config`) |
| **Survol** | Affiche l’infobulle complète (Wi-Fi, Bluetooth, Écran, Son/Micro, CPU/RAM/Ventilateur, Batterie complète) |
| **Touche `Échap`** | Ferme immédiatement la fenêtre |

### Légende des icônes dynamiques dans la barre

* **Luminosité** : `` (≤ 20 %, gris nuit) → `` (21–49 %, gris clair) → `` (50–79 %, blanc) → `` (80–100 %, doré)
* **Son** : `` (muet) • `` (0 %) • `` (1–49 %) • `` (50–79 % blanc, 80–100 % bleu, > 100 % orange)
* **Batterie** :
  * État : `` en charge • `` en décharge • `` branchée au seuil / pleine
  * Niveau : 5 paliers (`` → `` → `` → `` → ``)
  * Couleur : **Vert** Éco (`50–80 %`), **Bleu** Normal (`75–80 %`), **Orange** Travel (`95–100 %`), **Rouge** critique (en décharge ≤ 15 %)

---

## 2. Les 5 onglets de l'interface

### Onglet ` Contrôle`
* **Wi-Fi** : bouton rond bleu ON/OFF + bouton `▾` pour afficher les réseaux détectés (scan ``, icône cadenas ``, **boîte de dialogue mot de passe WPA2/WPA3** pour les nouveaux réseaux, boutons **Déconnecter** et **Oublier**).
* **Bluetooth** : bouton rond bleu ON/OFF + bouton `▾` pour connecter/déconnecter vos appareils appairés (**% de batterie**), bouton **`+ Nouveau`** pour **scanner et appairer un nouvel équipement**, et bouton **``** pour oublier un appareil.
* **Actions rapides** :
  * **Ne pas déranger (``)** : met en pause/réactive les notifications du plugin (et `dunstctl`/`makoctl` si présents) avec indicateur violet dans Waybar.
  * **Caféine (``)** : bloque la mise en veille et le verrouillage automatique via `systemd-inhibit` (`idle:sleep`) ; **au clic sur le bouton, choisissez directement la durée (`30 min`, `1h`, `1h30`, `2h`, `3h`, `4h` ou `∞ Infini`)**. Un second clic arrête Caféine. Temps restant affiché dans Waybar.
  * **Pomodoro (``, option activable dans `Config`)** : cycles Focus `25 min` / Pause `5 min` / Pause longue `15 min`, commandes Start/Pause/Reset/Skip, affichage dans Waybar et notifications automatiques.
  * **Mode Nuit (``)** : active/coupe le filtre lumière bleue via `wlsunset` ou `gammastep` (s’ils sont installés).
* **Média MPRIS** *(affiché automatiquement si `playerctl` détecte un lecteur actif)* : titre/artiste + boutons Précédent / Lecture-Pause / Suivant.
* **Écran** :
  * Curseur de luminosité (`5–100 %`) via `systemd-logind` (`busctl SetBrightness`, sans `sudo`).
  * Bouton rapide `60 Hz / 48 Hz` pour l’écran interne `eDP-1`.
  * **Sélecteur d’écran** (`eDP-1`, `HDMI-A-1`, `DP-*`…) + **Sélecteur Résolution & Fréquence** (applique immédiatement via `wlr-randr`).
* **Son & Micro** :
  * Curseur **Volume (`0–120 %`)** + bouton Mute sortie.
  * Sélecteur **Sortie audio** (bascule le périphérique par défaut et déplace automatiquement tous les flux actifs : navigateur, visio, lecteur…).
  * Curseur **Micro (`0–150 %`)** + bouton Mute micro.
  * Sélecteur **Entrée micro** (PC vs casque Bluetooth, déplace les flux d’enregistrement actifs).
* **Bandeau Casque Bluetooth** *(apparaît automatiquement lorsqu’un casque BT audio est connecté, avec **sélecteur déroulant** si plusieurs casques sont branchés et affichage du % de batterie)* :
  * **`Hi-Fi (A2DP)`** : qualité stéréo maximale (LDAC / AAC / SBC-XQ) et micro PC actif.
  * **`Son + Micro (HFP)`** : profil appel/visio (`mSBC`) basculant automatiquement la sortie et le micro sur le casque Bluetooth.
* **Capot fermé (`systemd-logind`)** : dans l’onglet **` Auto`**, configurez séparément l’action à la fermeture du capot **Sur batterie**, **Sur secteur** et **Avec écran externe / dock** (`Veille`, `Hibernation`, `Veille → Hiber.`, `Verrouiller`, `Rester allumé`, `Éteindre`). *(Nécessite `./install.sh --with-lid-control` pour appliquer sans mot de passe ; `systemd-logind` est rechargé par `SIGHUP` sans fermer votre session.)*
* **Barre Power style LXQt** : en bas de l’onglet **` Contrôle`**, accès direct au **Verrouillage** et au menu **`Quitter / Power…`** (tuiles inspirées de `lxqt-leave` : Déconnexion, Verrouiller, Veille, Hibernation, Redémarrer, Éteindre).
* **Profil CPU** : bascule `power-profiles-daemon` (`Éco`, `Équilibré`, `Performance`).
* **Mode de charge batterie (Dell)** :
  * **Éco (`50–80 %`)** : idéal en poste fixe permanent, préservation maximale de la batterie.
  * **Normal (`75–80 %`)** : idéal au quotidien, recharge jusqu’à 80 % dès que le niveau passe sous 75 %.
  * **Travel (`95–100 %`)** : charge complète avant un déplacement.
* **Télémétrie en direct** : jauges CPU (% + °C + MHz + limite RAPL PL1), RAM, Ventilateur/NVMe, et synthèse batterie (Watts, temps estimé, santé %, cycles).

### Onglet ` Système`
* Fiche technique complète de la batterie (mAh, Wh, conception, usure %, tension V, courant A, température, date de fabrication, modèle).
* Capteurs `hwmon` (CPU, NVMe, Wi-Fi, RAM, châssis, ventilateur RPM, compteur de throttles, swap).
* Utilisation disque `/`, **Top 5 CPU** et **Top 5 RAM**, raccourcis vers `pavucontrol`, `blueman-manager`, `nm-connection-editor`, `lxqt-config-monitor`, `lxqt-config`, `waybar-configurator`.

### Onglet ` Auto` (Automatisation)
Géré par le daemon léger `macos-cc-automator.service` (0 % CPU au repos) :
* **Profils Secteur (`Branché`) et Batterie (`Débranché`)** : pour chaque réglage (`Batterie`, `CPU`, `Écran %`, `Hz`, `Son`, `Wi-Fi`, `Bluetooth`), choisissez **« Inchangé »** ou la valeur à appliquer automatiquement.
* **Audio Bluetooth (à la connexion)** : choisissez le profil par défaut (`Son + Micro BT (HFP)`, `Hi-Fi (A2DP)` ou `Pas de changement`), la bascule auto de la sortie et du micro, le **gain micro** (100 % par défaut), et des **règles dédiées par casque appairé**.
* Les boutons **`Tester`** / **`Appliquer`** permettent de vérifier chaque profil immédiatement.

### Onglet ` Config`
* Cases à cocher pour choisir **exactement les éléments visibles** dans la barre Waybar.
* **Mode compact** (icônes seules sans texte), masquage du ventilateur à 0 RPM, fermeture au clic extérieur, action de la molette, intervalle de rafraîchissement.
* **Mode Méga-Plugin unifié** : remplace en 1 clic les anciens modules Waybar redondants (ou les restaure si décoché).
* **Langue** : `Auto (OS)` ou choix forcé (`Français`, `English`, `Español`, `Deutsch`, `Italiano`).
* **Notifications** : `Auto (système ou intégrées)`, `Intégrées macOS`, `Système uniquement` ou `Désactivées`, avec bouton **`Test`**.

### Onglet ` Aide`
* Version, numéro de build, informations système, état en direct du daemon `macos-cc-automator.service`, raccourcis développeur (`Sources`, `Config`, `Reload Bar`, `Logs Auto`) et mémo rapide.

---

## 3. Fichiers de configuration & dépannage

* Configuration utilisateur : `~/.config/macos-control-center/config.json`
* Mode développement / liens symboliques (`src/*.py` liés directement dans `~/.local/share/macos-control-center/`) :
  ```bash
  ./install.sh --dev
  ```
* Journaux des daemons (`macos-cc-automator.service` et `macos-cc-ui.service`) :
  ```bash
  journalctl --user -u macos-cc-automator.service -u macos-cc-ui.service -n 50 -f
  ```
* Optimisations batterie actives depuis **v1.8.6** :
  * Daemon UI résident (`macos-cc-ui.service`) : **0 réveil/s au repos** (`signal.set_wakeup_fd` + `QSocketNotifier` à la place d'un timer 1 Hz).
  * Rafraîchissement de l'UI filtré par onglet actif et `ThreadPoolExecutor` réutilisables.
  * Cache `load_config()` par `st_mtime_ns` (évite de relire/reparser le JSON inchangé).
  * Notifications Pomodoro centralisées dans `macos-cc-automator.service` et relance automatique de `udevadm monitor`.
* Tester le JSON envoyé à Waybar :
  ```bash
  ~/.local/bin/macos-cc-waybar status | jq .
  ```
* Tester une notification intégrée manuellement :
  ```bash
  python3 ~/.local/share/macos-control-center/notifier.py "Test" "Notification autonome macOS" 3000 ""
  ```
* Si les modes batterie Dell demandent un mot de passe : exécutez `./install.sh --with-dell-battery` pour installer la règle `/etc/sudoers.d/dell-battery-mode`.
