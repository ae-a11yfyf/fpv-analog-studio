# FPV Analog Studio

**Retour vidéo live, DVR et studio de post-production pour masques FPV analogiques, sous Windows.**

FPV Analog Studio transforme un PC Windows en station de réception pour masque FPV analogique
(type **Skyzone SJ-V01**) relié par sa sortie AV à une simple **clé d'acquisition vidéo USB**
(UVC, reconnue comme une webcam). L'application affiche le flux en direct avec une latence minimale,
l'enrichit d'outils intelligents pour l'entraînement, l'enregistre proprement et le restaure après
le vol grâce à un studio vidéo auto-adaptatif accéléré par IA.

---

## Fonctionnalités

### Retranscription live faible latence
- Détection automatique des périphériques vidéo USB (bouton **Rafraîchir**) et **mire de test**
  intégrée pour tout essayer sans matériel.
- Capture DirectShow dans un thread dédié prioritaire : l'affichage n'attend jamais les autres options.
- Filtres temps réel activables à chaud : **désentrelacement** PAL/NTSC, **netteté adaptative**,
  **contraste local (CLAHE)**, **débruitage léger** — coût de traitement affiché en direct.
- Plein écran immersif avec HUD (`F11`, double-clic, `Échap`).

### Vision intelligente (désactivée par défaut, 0 ms de latence ajoutée)
- **Option A — Télémétrie OSD par OCR** : lecture de la tension LiPo affichée par l'OSD Betaflight
  (Tesseract), graphique de décharge et **alerte vocale** Windows sous un seuil réglable.
- **Option B — Mode Race / Lap Timer visuel** : détection des passages de porte par couleur cible,
  chronométrage au centième, annonce vocale des temps et meilleur tour.

### Enregistreur DVR
- Bouton **REC / STOP** (raccourci `R`), chrono de vol, FPS réels et taille du fichier en direct.
- **Auto-REC** : démarre quand un signal valide remplace la neige, s'arrête à la perte du signal.
- **Filtre anti-neige** : les images de neige (micro-coupures) sont remplacées par la dernière image
  valide, avec mesure du bruit en direct pour régler le seuil.
- MP4 fragmenté (lisible même après une coupure) ou MKV, natif ou upscale 1080p, 50/60 FPS, débit
  réglable, audio optionnel, double flux brut + traité, encodeurs GPU NVIDIA / Intel / AMD.

### Studio Post-Vol Pro auto-adaptatif
- Galerie des vols, import de vidéos externes, lecteur, **découpe** et **comparateur Avant / Après**
  à curseur glissant, capture PNG HD.
- **Analyse automatique avant rendu** : entrelacement réel (`idet`), bruit, exposition, dominante
  couleur, niveau de détail et mouvement. Chaque filtre n'est appliqué que si la mesure le justifie.
- **Étalonnage cinéma** : niveaux, courbe tonale douce (ombres / hautes lumières), correction des
  dominantes verte ou jaune, vibrance sélective, netteté **CAS** sans halos.
- **Génération de frames IA RIFE** (60 / 120 FPS, ralenti 0,5x) avec protection des coupures de
  scène (`scdet`) : aucune image fantôme entre deux plans.
- **Super-résolution IA Real-ESRGAN**, fusionnée avec Lanczos pour éviter l'effet « plastique ».
- 3 profils — **Master Pro**, **Fluidité IA 60/120 FPS**, **Restauration Extrême** — et un curseur
  global **Subtil → Cinéma**. Encodage final x264 CRF 16 *slow*, BT.709.

### Guide intégré
Accordéon dépliable : branchement matériel pas-à-pas, tutoriel Mode Race, tutoriel Studio et
tableau d'impact de chaque option sur le CPU / GPU et la latence.

---

## Télécharger et lancer (utilisateurs)

1. Rendez-vous sur la page **Releases** du dépôt :
   **https://github.com/ae-a11yfyf/fpv-analog-studio/releases**
2. Téléchargez **`FPVAnalogStudio-Windows.zip`** (dernière version).
3. Faites un clic droit sur l'archive → **Extraire tout…**, puis choisissez un dossier (par exemple
   `Documents\FPVAnalogStudio`). Ne lancez pas l'application depuis l'intérieur du zip.
4. Ouvrez le dossier extrait et lancez **`FPVAnalogStudio.exe`**.
5. **Windows SmartScreen** : l'exécutable n'étant pas signé numériquement, Windows peut afficher
   « Windows a protégé votre ordinateur ». Cliquez sur **Informations complémentaires**, puis sur
   **Exécuter quand même**. Cet avertissement n'apparaît qu'au premier lancement.

**Configuration requise** : Windows 10 ou 11 (64 bits), une clé d'acquisition vidéo USB (UVC) pour
le live. Pour les profils IA du Studio : une carte graphique compatible **Vulkan** (NVIDIA, AMD ou
Intel récente). FFmpeg, RIFE et Real-ESRGAN sont **inclus** dans l'archive.

**Option A — OCR de la tension batterie** (facultatif) : installez Tesseract OCR, puis relancez
l'application.

```powershell
winget install UB-Mannheim.TesseractOCR
```

### Branchement en bref
Sortie jack 3,5 mm **AV OUT** du masque → câble jack 4 pôles vers 3 RCA → fiche vidéo (essayez
jaune, rouge puis blanche) sur l'entrée CVBS de la clé USB → port USB 3 du PC. Le guide intégré
(bas de la fenêtre, `F1`) détaille chaque étape.

### Raccourcis
| Touche | Action |
|---|---|
| `F11` / double-clic | Plein écran |
| `Échap` | Quitter le plein écran / annuler une sélection de zone |
| `R` | REC / STOP |
| `F1` | Ouvrir / fermer le guide |

---

## Installation pour les développeurs

Prérequis : Windows 10/11, **Python 3.12+**, Git.

```powershell
git clone https://github.com/ae-a11yfyf/fpv-analog-studio.git
cd fpv-analog-studio

# .venv + dépendances + FFmpeg + RIFE + Real-ESRGAN + polices (option -SkipRealESRGAN)
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1

# Lancer l'application depuis les sources
.venv\Scripts\python.exe main.py

# Tests : unitaires, intégration FFmpeg / RIFE réelle et audit de bout en bout de l'interface
.venv\Scripts\python.exe -m pytest

# Compiler l'exécutable (dist\FPVAnalogStudio\FPVAnalogStudio.exe)
powershell -ExecutionPolicy Bypass -File scripts\build_exe.ps1

# Build de publication : sans raccourcis, avec l'archive FPVAnalogStudio-Windows.zip
powershell -ExecutionPolicy Bypass -File scripts\build_exe.ps1 -NoShortcuts -Zip
```

Le build exécute d'abord toute la suite de tests et s'interrompt au moindre échec. Les outils sont
téléchargés depuis leurs dépôts officiels ; les archives RIFE et Real-ESRGAN sont vérifiées par
empreinte SHA256. Le test du micro réel est facultatif : `$env:FPV_TEST_AUDIO = "1"`.

### Architecture

```
fpv-analog-studio/
├── main.py                    Point d'entrée (sources et PyInstaller)
├── fpv_studio.spec            Recette PyInstaller (mode dossier, fenêtré)
├── scripts/                   setup · get_ffmpeg · get_ai_tools · get_fonts · build_exe · create_shortcuts
├── assets/                    Icônes SVG, polices (téléchargées)
├── tools/                     (non versionné) ffmpeg · rife · realesrgan · tesseract
├── fpv_studio/
│   ├── core/                  Logique pure, testable sans matériel ni Qt
│   │   ├── frame_ops.py           Filtres live (désentrelacement, netteté, CLAHE, débruitage)
│   │   ├── signal_detector.py     Neige / absence de signal + hystérésis (Auto-REC)
│   │   ├── color_tracker.py       Couleur cible et couverture (Mode Race)
│   │   ├── lap_timer.py           Détection de passage et chronométrage
│   │   ├── voltage_ocr.py         Pré-traitement OSD + Tesseract
│   │   ├── voltage_monitor.py     Lissage, nombre de cellules, alertes
│   │   ├── dvr_command.py         Commande FFmpeg du DVR
│   │   ├── video_analysis.py      Analyse automatique (idet, bruit, exposition, couleur…)
│   │   ├── restoration_plan.py    Décisions dosées (profil × intensité)
│   │   ├── ffmpeg_pipeline.py     Passes du rendu Pro (FFmpeg + RIFE + Real-ESRGAN)
│   │   ├── scene_repair.py        Aucune image interpolée à travers une coupure
│   │   └── …                      devices, ffmpeg_locator, media_probe, aspect, tts, proc
│   ├── live/                  Threads temps réel : capture, DVR, OCR, Race, orchestration
│   ├── studio/                Analyse, rendu, lecteur, miniatures, détection des outils IA
│   └── ui/                    Thème, fenêtre, pages Live et Studio, widgets, guide
└── tests/                     Unitaires, intégration réelle et audit UI de bout en bout
```

**Modèle de threads** : la capture tourne dans un `QThread` prioritaire et ne fait que publier la
dernière image. L'affichage, le DVR (cadenceur + FFmpeg), l'OCR et le Mode Race la consomment dans
leurs propres threads ; une image en retard est écrasée, jamais mise en file. Le Studio exécute
l'analyse et le rendu en arrière-plan, avec progression, estimation du temps restant et annulation
sans jamais écraser un fichier existant.

### FFmpeg
Ordre de recherche : chemin choisi dans l'application (bouton FFmpeg en haut à droite) →
`tools\ffmpeg\bin\ffmpeg.exe` → `ffmpeg` du `PATH` → `imageio-ffmpeg` (développement). Les filtres
et encodeurs disponibles sont détectés au démarrage ; un FFmpeg incomplet est signalé avant tout
rendu. Les processus sont lancés sans fenêtre console.

---

## Confidentialité

L'application ne se connecte à aucun service en ligne et n'envoie aucune donnée. Les paramètres et
le journal sont stockés localement (`%APPDATA%\FPVAnalogStudio`), les images temporaires du Studio
dans `%LOCALAPPDATA%\FPVAnalogStudio` (purgées automatiquement), les vidéos dans le dossier choisi.

## Licences

FPV Analog Studio est un logiciel libre distribué sous licence **GNU GPL v3** : voir [LICENSE](LICENSE).
Vous pouvez l'utiliser, l'étudier, le modifier et le redistribuer, à condition de publier vos
modifications sous la même licence.

Les composants tiers (FFmpeg, RIFE, Real-ESRGAN, Qt / PyQt6, OpenCV, polices…) et leurs licences
sont listés dans [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
