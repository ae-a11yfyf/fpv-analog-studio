# Composants tiers et licences

FPV Analog Studio s'appuie sur les logiciels libres suivants. L'archive Windows publiée dans les
Releases redistribue certains d'entre eux (colonne « Inclus ») ; leurs licences s'appliquent à ces
composants, indépendamment de la licence du code de FPV Analog Studio (GNU GPL v3, voir
[LICENSE](LICENSE)).

| Composant | Rôle | Licence | Inclus | Source |
|---|---|---|---|---|
| Python 3 | Environnement d'exécution | PSF License | oui | https://www.python.org |
| PyQt6 | Interface graphique | GPL v3 | oui | https://www.riverbankcomputing.com/software/pyqt/ |
| Qt 6 | Bibliothèque graphique | LGPL v3 | oui | https://www.qt.io/licensing |
| OpenCV (opencv-python) | Capture vidéo, filtres live, analyse | Apache 2.0 | oui | https://github.com/opencv/opencv-python |
| NumPy | Calcul numérique | BSD-3-Clause | oui | https://numpy.org |
| pywin32 | Synthèse vocale Windows (SAPI5) | PSF License | oui | https://github.com/mhammond/pywin32 |
| pyttsx3 | Synthèse vocale (repli) | MPL 2.0 | oui | https://github.com/nateshmbhat/pyttsx3 |
| pytesseract | Interface OCR | Apache 2.0 | oui | https://github.com/madmaze/pytesseract |
| PyInstaller (bootloader) | Création de l'exécutable | GPL v2 + exception de redistribution | oui | https://pyinstaller.org |
| FFmpeg (build GPL BtbN) | Encodage DVR, pipeline Studio | GPL v3 (voir `tools/ffmpeg/LICENSE.txt`) | oui | https://ffmpeg.org — build : https://github.com/BtbN/FFmpeg-Builds |
| rife-ncnn-vulkan | Génération de frames IA (GPU) | MIT (voir `tools/rife/LICENSE`) | oui | https://github.com/nihui/rife-ncnn-vulkan |
| Modèles RIFE v4.6 | Poids du réseau d'interpolation | MIT | oui | https://github.com/hzwer/ECCV2022-RIFE |
| realesrgan-ncnn-vulkan | Super-résolution IA (GPU) | MIT | oui | https://github.com/xinntao/Real-ESRGAN-ncnn-vulkan |
| Modèles Real-ESRGAN | Poids du réseau de super-résolution | BSD-3-Clause | oui | https://github.com/xinntao/Real-ESRGAN |
| Inter | Police d'interface | SIL Open Font License 1.1 | oui | https://github.com/rsms/inter |
| JetBrains Mono | Police à chasse fixe | SIL Open Font License 1.1 | oui | https://github.com/JetBrains/JetBrainsMono |
| Tesseract OCR | Lecture de la tension OSD | Apache 2.0 | non (installation optionnelle) | https://github.com/tesseract-ocr/tesseract |

## Obligations liées aux licences GPL

- **FFmpeg** est distribué sous forme binaire, sans modification. Son code source correspondant est
  disponible sur https://ffmpeg.org/download.html et la recette de compilation du build utilisé sur
  https://github.com/BtbN/FFmpeg-Builds.
- **PyQt6** est sous licence GPL v3 : toute redistribution de l'application compilée doit
  s'accompagner de l'accès à son code source complet, fourni par ce dépôt GitHub.

Les marques citées (Skyzone, Betaflight, Windows…) appartiennent à leurs propriétaires respectifs ;
FPV Analog Studio n'est affilié à aucun d'eux.
