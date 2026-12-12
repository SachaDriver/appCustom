# Atelier du bureau

Atelier du bureau est une application GTK pour personnaliser Ubuntu. Elle rassemble les fonds d’écran, les couleurs du bureau, les animations, les raccourcis et les sauvegardes dans une seule fenêtre.

## Installation sur Ubuntu 24.04 LTS

La version de référence utilise GNOME Shell 46. Accepte d’abord l’invitation au dépôt privé et ouvre ce dépôt en étant connecté à GitHub.

**Depuis le navigateur.** Choisis **Code → Download ZIP**, extrais le fichier et ouvre un terminal dans le dossier extrait. Lance ensuite `/usr/bin/python3 installer.py`.

**Avec Git.** Si ton terminal est déjà connecté à GitHub, exécute ces commandes.

```bash
git clone https://github.com/SachaDriver/appCustom.git
cd appCustom
./install.sh
```

Ouvre ensuite **Atelier du bureau** depuis le menu des applications. L’installation se fait dans ton compte utilisateur. Si elle vient de préparer des extensions GNOME, ferme puis rouvre ta session pour que GNOME les détecte. Sur le Bureau, un lanceur qui affiche une croix rouge demande un clic droit sur **Autoriser le lancement**. L’onglet **Raccourcis** permet de le recréer.

Si ton système ne possède pas GTK 4 ou le support Python de GNOME, installe d’abord ces paquets Ubuntu.

```bash
sudo apt install git python3-gi gir1.2-gtk-4.0 gnome-shell
```

Pour voir les fonctionnalités disponibles sur ton poste, lance `./install.sh --verifier`. Sur un poste administré, le service informatique peut installer les paquets manquants.

## Utilisation

| Onglet | Tu peux y faire |
| --- | --- |
| Fonds d’écran | Importer des fichiers ou un projet complet, chercher et trier, gérer les favoris et choisir le fond de chaque mode. Une scène Wallpaper Engine peut être importée par son dossier complet ou par archive ZIP. Si tu sélectionnes ses fichiers ensemble, Atelier les regroupe depuis `project.json` et conserve leur arborescence. Une vidéo peut servir à créer une image fixe pour le mode sérieux. |
| En ligne | Chercher des images publiques sur Wallhaven et importer des fiches ou liens de téléchargement publics de VSThemes. |
| Couleurs et Bureau | Régler le dock, la barre du haut, les menus GTK, les couleurs, l’accueil Firefox et les actions de Fichiers. |
| Animations et Kitty et curseur | Régler les effets que ton installation prend en charge, personnaliser Kitty, importer un thème XCursor ou un pack ZIP, puis choisir séparément la forme normale, le lien, le texte, le chargement, le déplacement et les redimensionnements. Le pack importé reste inactif jusqu’à son application. |
| Modes et Raccourcis | Passer entre **Animé** et **Sérieux** et créer ou réparer les lanceurs sur le Bureau. |
| Sauvegardes | Enregistrer les réglages, récupérer des éléments par catégorie et remettre les styles Firefox dans un profil récent. |

## Fonctions facultatives

- **Vidéo** — Hanabi fait partie des extensions fournies. Le décodage vidéo s’appuie sur FFmpeg et GStreamer. Si nécessaire sur Ubuntu 24.04, installe `ffmpeg libgtk-4-media-gstreamer gstreamer1.0-libav`.
- **Scènes Wallpaper Engine** — installe le moteur Linux compatible et son extension GNOME. Atelier reconnaît un moteur dans le `PATH` ou sous `~/.local/opt/linux-wallpaperengine/`. Certaines scènes demandent aussi leur dossier `assets`. [Linux Wallpaper Engine](https://github.com/WallpaperEngineLover/linux-wallpaperengine-kde)
- **Kitty et copier le chemin** — les paquets Ubuntu `kitty` et, selon la session, `wl-clipboard` ou `xclip`, complètent ces options.
- **VSThemes** — `gir1.2-webkit-6.0` permet l’affichage web intégré quand WebKit peut démarrer dans son bac à sable. L’Atelier peut aussi afficher un aperçu des fiches publiques et importer les fichiers téléchargés. Un refus du site ou une limitation de débit peut demander de finir le téléchargement dans ton navigateur.
- **Firefox** — ouvre Firefox une première fois pour créer son profil. Après une réparation ou un changement de style, ferme complètement Firefox et rouvre-le.

Les fonds, les images d’accueil et les thèmes de curseur se choisissent sur le poste qui utilise l’application. Les images et paramètres personnels vivent dans le compte local. Les sauvegardes sont stockées dans `~/.local/share/atelier-bureau/sauvegardes/`.

## Mettre à jour

Dans le dossier du dépôt, exécute `git pull` puis `./install.sh`. L’installateur conserve la bibliothèque et les sauvegardes. Rouvre Atelier du bureau après la mise à jour. Tu peux aussi passer `--sans-extensions` ou `--sans-raccourcis`.

## Développement

```bash
/usr/bin/python3 -m unittest discover -s tests -v
```

Les tests d’installation utilisent un dossier personnel temporaire. Voir [LICENCES.md](LICENCES.md) pour les extensions et leurs projets d’origine.

## Fonds d’exemple

Dans **Fonds d’écran → Importer un projet complet**, choisis l’un de ces dossiers.

- [Bocchi Terminal](exemples/Bocchi-Terminal) reprend le [projet Workshop de bemuse](https://steamcommunity.com/sharedfiles/filedetails/?id=3046496278). Clique sur les dossiers à gauche puis sur un fichier WebM pour changer l’animation. Sous GNOME/X11 avec Desktop Icons, Atelier utilise un relais de clics pour ce fond si `xwininfo` est disponible (paquet Ubuntu `x11-utils`).
- [Reze Manga Scroll](exemples/Reze-Manga-Scroll) est une adaptation Web de la [scène Workshop](https://steamcommunity.com/sharedfiles/filedetails/?id=2423807815). Les bandes défilent sans les ressources de la version Windows de Wallpaper Engine. Les particules et déformations de la scène originale ne sont pas incluses.

Ces deux exemples utilisent la prise en charge Web du moteur Linux. Les images et autres ressources issues des fonds restent attribuées à leurs auteurs et ne relèvent pas de la licence MIT du code de l’Atelier.
