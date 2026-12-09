# FPV Analog Studio

Application desktop Windows pour masque FPV analogique (Skyzone SJ-V01 → câble jack/RCA → clé
d'acquisition USB UVC) : **retour vidéo live faible latence**, **DVR paramétrable anti-neige**,
**options intelligentes** (OCR tension batterie, Lap Timer visuel) et **studio post-vol**
(génération de frames, restauration analogique, upscale 1080p, comparateur avant/après).

## Démarrage rapide

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1     # venv + dépendances + FFmpeg + polices
.venv\Scripts\python.exe main.py                                # lancer l'application
powershell -ExecutionPolicy Bypass -File scripts\build_exe.ps1  # -> dist\FPVAnalogStudio\FPVAnalogStudio.exe
```

`build_exe.ps1` crée aussi les raccourcis « FPV Analog Studio » sur le Bureau et dans le Menu Démarrer
(option `-NoShortcuts` pour s'en passer ; `scripts\create_shortcuts.ps1` les recrée seuls).

Optionnel : `winget install UB-Mannheim.TesseractOCR` (Option A — OCR batterie) et
`rife-ncnn-vulkan` dans `tools\rife\` (interpolation IA). Sans matériel, choisissez la source
**« Mire de test »** : image animée avec OSD tension, porte rouge périodique et rafales de neige.

Raccourcis : `F11` plein écran · `Échap` sortir · `R` REC/STOP · `F1` guide · double-clic vidéo = plein écran.

## Architecture

```
fpv-analog-studio/
├── main.py                      Point d'entrée (aussi utilisé par PyInstaller)
├── fpv_studio.spec              Build PyInstaller (onedir, fenêtré)
├── requirements*.txt
├── scripts/                     setup.ps1 · get_ffmpeg.ps1 · get_fonts.ps1 · build_exe.ps1
├── tools/                       (non versionné) ffmpeg/ · tesseract/ · rife/  → copiés à côté de l'exe
├── assets/                      icons/ (SVG) · fonts/ (Inter, JetBrains Mono — téléchargées)
├── fpv_studio/
│   ├── app.py · config.py · paths.py · logging_setup.py
│   ├── core/        Logique pure, testable sans Qt ni matériel
│   │   ├── frame_ops.py         Désentrelacement, netteté adaptative, CLAHE, débruitage
│   │   ├── signal_detector.py   Neige / absence de signal + hystérésis (Auto-REC)
│   │   ├── color_tracker.py     Couleur cible + couverture (Mode Race)
│   │   ├── lap_timer.py         Détection de passage + chrono au centième
│   │   ├── voltage_ocr.py       Pré-traitement OSD + Tesseract
│   │   ├── voltage_monitor.py   Médiane, nb de cellules, alerte soutenue
│   │   ├── ffmpeg_locator.py    Recherche FFmpeg + capacités (filtres / encodeurs GPU)
│   │   ├── ffmpeg_pipeline.py   Passes du rendu Studio (minterpolate / RIFE / vidstab)
│   │   ├── dvr_command.py       Commande FFmpeg du DVR (rawvideo via stdin)
│   │   ├── devices.py · media_probe.py · ffmpeg_progress.py · aspect.py · tts.py · proc.py
│   ├── live/        Threads temps réel
│   │   ├── capture_worker.py    QThread prioritaire : lecture → classification → filtres → diffusion
│   │   ├── recorder.py          Cadenceur à FPS fixe + 1 ou 2 processus FFmpeg
│   │   ├── analysis_workers.py  OCR et Race, chacun dans son thread (« dernière image »)
│   │   ├── controller.py        Orchestration + Auto-REC + annonces vocales
│   │   └── sources.py           Carte UVC (DirectShow/MSMF) ou mire de simulation
│   ├── studio/      render_job.py · player_worker.py · thumbnails.py · rife.py
│   └── ui/          theme.py (charte Blanc & Beige Sable) · main_window.py · guide_*.py
│       ├── widgets/             video_view (HUD + sélection) · compare_view · timeline · voltage_graph · card
│       ├── live/                Cartes Source, Filtres, DVR (+ barre REC), Options A/B, page Live
│       └── studio/              Galerie, panneau de rendu, page Studio
└── tests/                       Unitaires + intégration FFmpeg réelle
```

### Modèle de threads (zéro latence ajoutée par les options)

```
Clé USB ──► CaptureWorker (QThread TimeCritical)
              │ lecture bloquante cadencée par la carte, buffer = 1
              │ mesure neige (0,2 ms) → filtres (2–5 ms)
              ├──► boîte aux lettres ──► UI (repaint de la DERNIÈRE image uniquement)
              ├──► Recorder.push()   (affectation de référence) ──► thread cadenceur ──► FFmpeg stdin
              ├──► OcrWorker.offer() (non bloquant, images en retard écrasées)
              └──► RaceWorker.offer()
Studio : RenderJob (QThread) ──► FFmpeg -progress pipe:1   ·   PlayerWorker (QThread) ──► comparateur
```

## Bibliothèques

| Rôle | Bibliothèque |
|---|---|
| Interface | PyQt6 (≥ 6.7) |
| Capture + filtres live | opencv-python (backend DirectShow), numpy |
| Encodage DVR + Studio | FFmpeg (binaire externe, sous-processus) |
| Voix | SAPI5 via pywin32 → repli pyttsx3 → repli PowerShell System.Speech |
| OCR | pytesseract + Tesseract (installé séparément) |
| Secours FFmpeg | imageio-ffmpeg (en mode développement seulement) |
| Build | PyInstaller (onedir) |

## Gestion de FFmpeg sous Windows

Ordre de recherche (`core/ffmpeg_locator.py`) :
1. chemin choisi dans l'application (bouton « FFmpeg » en haut à droite) ;
2. `tools\ffmpeg\bin\ffmpeg.exe` à côté de l'exe (installé par `scripts\get_ffmpeg.ps1` : build GPL
   BtbN avec x264, **libvidstab**, NVENC/QSV/AMF, + `ffprobe`) ;
3. `ffmpeg` du `PATH` (`winget install Gyan.FFmpeg`) ;
4. binaire d'`imageio-ffmpeg` (développement).

Les capacités sont détectées au démarrage (`-filters`, `-encoders`) : la stabilisation est grisée sans
vidstab, les encodeurs GPU ne sont proposés que s'ils existent. Tous les processus sont lancés avec
`CREATE_NO_WINDOW` (pas de console qui clignote dans l'exe). Le DVR écrit en **MP4 fragmenté**
(lisible même après un arrêt brutal) ou en MKV.

## Tests

```powershell
.venv\Scripts\python.exe -m pytest -q          # unitaires + intégration (FFmpeg requis pour 2 tests)
```

Les paramètres sont stockés dans `%APPDATA%\FPVAnalogStudio\settings.json`, le journal dans `app.log`.
