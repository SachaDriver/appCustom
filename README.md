# Atelier du bureau

Atelier du bureau est une application GTK pour personnaliser Ubuntu. Elle rassemble les fonds d’écran, les couleurs du bureau, les animations, les raccourcis et les sauvegardes dans une seule fenêtre.

## Installer ou mettre à jour sur un PC de l’IUT

Sur Ubuntu 24.04 GNOME x86-64, ferme l’Atelier s’il est ouvert. Ouvre un terminal avec **Ctrl + Alt + T**, colle ce bloc en entier et appuie sur **Entrée**. Aucun droit administrateur nécessaire.

```bash
(
  set -e
  dossier=$(mktemp -d)
  git clone --depth 1 --branch main https://github.com/SachaDriver/appCustom.git "$dossier/appCustom"
  bash "$dossier/appCustom/install.sh" --complet
  "$HOME/.local/bin/atelier-bureau"
)
```

L’Atelier s’ouvre automatiquement. Si le terminal indique que des extensions ont été préparées, **déconnecte-toi puis reconnecte-toi une fois** pour que GNOME les détecte. Ouvre ensuite **Atelier du bureau** sur le Bureau. Si un raccourci porte une croix rouge, fais un clic droit dessus et choisis **Autoriser le lancement**.

Le bloc installe l’application, les quatre raccourcis, les extensions compatibles, Kitty et Linux Wallpaper Engine dans ton dossier personnel. Il ajoute les deux exemples à ta bibliothèque. Tu peux relancer le même bloc pour mettre à jour l’application en conservant tes réglages, tes sauvegardes et les composants portables déjà présents.

## Utilisation

| Onglet | Tu peux y faire |
| --- | --- |
| Accueil | Voir le mode actif et les fonds associés, basculer, parcourir les favoris ou ouvrir la corbeille. |
| Fonds d’écran | Importer des fichiers ou un projet complet, chercher et trier, gérer les favoris et choisir le fond de chaque mode. Une scène Wallpaper Engine peut être importée par son dossier complet ou par archive ZIP. Si tu sélectionnes ses fichiers ensemble, Atelier les regroupe depuis `project.json` et conserve leur arborescence. Une vidéo peut servir à créer une image fixe pour le mode sérieux. |
| Wallhaven | Chercher et importer des fonds fixes. |
| Pinterest | Ouvrir une recherche dans le navigateur, puis importer une image enregistrée. |
| Firefox | Choisir le style standard, transparent, graphite ou lavande. Ajuster les couleurs et l’opacité puis enregistrer le résultat pour le mode actif. |
| Couleurs et Bureau | Régler le dock, la barre du haut, les menus GTK, les couleurs, l’accueil Firefox et les actions de Fichiers. |
| Animations, Kitty et Curseurs | Régler les effets que ton installation prend en charge, personnaliser Kitty, importer un thème XCursor ou un pack ZIP, puis choisir séparément la forme normale, le lien, le texte, le chargement, le déplacement et les redimensionnements. Le pack importé reste inactif jusqu’à son application. |
| Raccourcis | Passer entre **Animé** et **Sérieux** et créer ou réparer les lanceurs sur le Bureau. |
| Sauvegardes | Enregistrer les réglages, récupérer des éléments par catégorie et remettre les styles Firefox dans un profil récent. |
| Diagnostic | Vérifier les fichiers des fonds, les lanceurs et la détection des profils Firefox. Le contrôle ne lance aucun moteur. |

## Utilisation quotidienne

**Ctrl + H** ouvre l’accueil, **Ctrl + F** recherche un fond et **Ctrl + O** ouvre l’import multiple. Dans Couleurs, essaie une palette puis applique-la pour l’enregistrer. Annuler recharge les valeurs enregistrées.

Dans **Raccourcis → Nouveau raccourci**, sélectionne **Alterner les deux modes** ou **Fond favori suivant** et donne un nom au bouton. Ces deux lanceurs sont facultatifs. Le second parcourt les favoris dans l’ordre d’ajout et ignore les fichiers absents. Seules les images fixes sont retenues en mode sérieux. Pour utiliser une vidéo dans ce mode, sélectionne-la dans Fonds d’écran puis clique sur **Pour le mode sérieux** afin de créer son image fixe.

Après un changement de mode, rouvre Firefox et Fichiers pour actualiser les fenêtres déjà ouvertes. Si une bascule échoue, l’Atelier tente de réappliquer le mode précédent. Le bouton **Détails** permet de consulter les messages longs.

## Configurations partagées

Le bloc d’installation ajoute deux configurations de Sacha dans **Sauvegardes**. Choisis un profil, clique sur **Restaurer** et sélectionne les catégories voulues. Les profils contiennent les réglages du bureau, les styles Firefox, les couleurs de Kitty et les raccourcis. Les fonds personnels, les images d’accueil et les scripts de terminal sont exclus. L’Atelier sauvegarde tes réglages courants avant la restauration.

## Compatibilité

Le bloc utilise les outils déjà fournis par les postes de l’IUT, dont Git, curl, Python 3, GTK 4, GNOME, FFmpeg et ffprobe. Les archives de [Kitty](https://github.com/kovidgoyal/kitty) et du [moteur Linux](https://github.com/WallpaperEngineLover/linux-wallpaperengine-kde) sont vérifiées par SHA-256 avant extraction. Certaines scènes exigent les ressources de leur auteur. Ouvre Firefox au moins une fois pour créer ton profil.

Voir [LICENCES.md](LICENCES.md) pour les extensions et leurs projets d’origine.

## Affichage des fonds fixes

Dans **Fonds d’écran → Affichage du fond fixe**, choisis le cadrage puis clique sur **Appliquer l’affichage**. Le réglage est mémorisé par l’Atelier et s’applique aux images fixes, y compris les captures vidéo utilisées en mode sérieux.

## Importer un projet téléchargé

Ouvre le [Workshop Wallpaper Engine](https://steamcommunity.com/app/431960/workshop/) ou [VSThemes](https://vsthemes.org/en/wallpapers/). Sur [ManifestDex](https://manifestdex.com/workshop/431960), recherche le fond par son titre ou son identifiant Workshop et récupère l’archive si elle est disponible.

Dans **Fonds d’écran**, choisis **Importer fichiers ou ZIP** ou sélectionne le dossier complet du projet. Conserve `project.json` et les fichiers associés. Le moteur Linux prend en charge les projets vidéo, Web et scène, avec des limites selon les fichiers du projet.

## Fonds d’exemple

Dans **Fonds d’écran**, choisis un exemple puis clique sur **Pour le mode animé**. Si tu as supprimé un exemple, tu peux réimporter son dossier complet depuis le dépôt.

- [Bocchi Terminal](exemples/Bocchi-Terminal) reprend le [projet Workshop de bemuse](https://steamcommunity.com/sharedfiles/filedetails/?id=3046496278). Clique sur les dossiers à gauche puis sur un fichier WebM pour changer l’animation. Sous GNOME/X11 avec Desktop Icons, Atelier utilise un relais de clics pour ce fond si `xwininfo` est disponible (paquet Ubuntu `x11-utils`).
- [Reze Manga Scroll](exemples/Reze-Manga-Scroll) est une adaptation Web de la [scène Workshop](https://steamcommunity.com/sharedfiles/filedetails/?id=2423807815). Les bandes défilent sans les ressources de la version Windows de Wallpaper Engine. Les particules et déformations de la scène originale ne sont pas incluses.

Ces deux exemples utilisent la prise en charge Web du moteur Linux. Les images et autres ressources issues des fonds restent attribuées à leurs auteurs et ne relèvent pas de la licence MIT du code de l’Atelier.
