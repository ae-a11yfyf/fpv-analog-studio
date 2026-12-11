# Publier FPV Analog Studio sur GitHub (dépôt public + Release Windows)

Procédure complète, de votre PC jusqu'à une page **Releases** où chacun peut télécharger
`FPVAnalogStudio-Windows.zip`. Toutes les commandes se lancent dans **PowerShell**, depuis le
dossier du projet :

```powershell
cd "C:\chemin\vers\fpv-analog-studio"     # le dossier qui contient main.py
```

> Les commandes ci-dessous sont déjà personnalisées pour le compte GitHub `ae-a11yfyf`.

---

## Étape 0 — Outils nécessaires (une seule fois)

```powershell
git --version          # Git installé ?
gh --version           # GitHub CLI installé ? Sinon : winget install GitHub.cli
gh auth login          # GitHub.com → HTTPS → « Login with a web browser »
```

## Étape 1 — Créer le dépôt vierge sur github.com

1. Connectez-vous sur https://github.com, cliquez sur **+** (en haut à droite) → **New repository**.
2. **Repository name** : `fpv-analog-studio`.
3. **Description** (facultatif) : `Retour vidéo live, DVR et studio IA pour masques FPV analogiques`.
4. Cochez **Public**.
5. **Ne cochez rien d'autre** : pas de README, pas de .gitignore, pas de licence (le projet les
   contient déjà ; un dépôt non vierge provoquerait un conflit au premier envoi).
6. Cliquez sur **Create repository**.

## Étape 2 — Protéger votre adresse e-mail (historique Git)

Chaque commit enregistre le nom et l'e-mail de son auteur, **visibles publiquement**. Utilisez
l'adresse anonyme fournie par GitHub :

1. GitHub → **Settings** → **Emails** : cochez **Keep my email addresses private** et
   **Block command line pushes that expose my email**.
2. Copiez l'adresse affichée : `366578576+ae-a11yfyf@users.noreply.github.com`.
3. Configurez-la pour ce dépôt, puis réattribuez les commits existants (encore jamais publiés) :

```powershell
git config user.email "366578576+ae-a11yfyf@users.noreply.github.com"
git config user.name  "ae-a11yfyf"
git rebase -r --root --exec "git commit --amend --no-edit --reset-author"
git log --format="%h %an <%ae>"     # toutes les lignes doivent montrer l'adresse noreply
```

## Étape 3 — Vérifier qu'aucun fichier personnel ne part en ligne

```powershell
git status
git add -A
git status --short                                   # liste exacte de ce qui sera publié

# Doit n'afficher AUCUNE ligne (ni binaires, ni environnement, ni vidéos) :
git ls-files --cached | Select-String -Pattern '^(tools|\.venv|venv|dist|build)/|\.(mp4|mkv|avi|mov|zip|log)$'

# Doit n'afficher AUCUNE ligne (aucun chemin personnel dans les fichiers suivis) :
git grep -n -I -i -e "C:\\Users\\" -e "OneDrive" -- . ":(exclude)TUTO_GITHUB.md"

# Confirme que les dossiers lourds sont bien ignorés (une ligne par dossier) :
git check-ignore -v tools .venv dist build
```

## Étape 4 — Premier envoi du code

```powershell
git commit -m "feat: FPV Analog Studio 1.0.0"
git branch -M main
git remote add origin https://github.com/ae-a11yfyf/fpv-analog-studio.git
git push -u origin main
```

Rafraîchissez la page du dépôt : le README s'affiche avec la présentation du projet.

## Étape 5 — Compiler la version finale et l'archive

```powershell
powershell -ExecutionPolicy Bypass -File scripts\build_exe.ps1 -NoShortcuts -Zip
```

Ce script exécute toute la suite de tests, compile `dist\FPVAnalogStudio\FPVAnalogStudio.exe`, y
ajoute FFmpeg, RIFE v4.6, Real-ESRGAN et les licences, puis crée **`FPVAnalogStudio-Windows.zip`** à
la racine du projet. Alternative manuelle à l'option `-Zip` :

```powershell
Compress-Archive -Path dist\FPVAnalogStudio -DestinationPath FPVAnalogStudio-Windows.zip -Force
```

**Testez l'archive comme un utilisateur** avant de la publier :

```powershell
Expand-Archive FPVAnalogStudio-Windows.zip -DestinationPath "$env:TEMP\fpv-test" -Force
& "$env:TEMP\fpv-test\FPVAnalogStudio\FPVAnalogStudio.exe"
```

## Étape 6 — Créer la Release GitHub v1.0.0

```powershell
gh release create v1.0.0 FPVAnalogStudio-Windows.zip `
  --repo ae-a11yfyf/fpv-analog-studio `
  --title "FPV Analog Studio 1.0.0" `
  --notes "Première version publique. Téléchargez FPVAnalogStudio-Windows.zip, extrayez-le puis lancez FPVAnalogStudio.exe (SmartScreen : Informations complémentaires → Exécuter quand même). OCR batterie optionnel : winget install UB-Mannheim.TesseractOCR."
```

La release est en ligne sur `https://github.com/ae-a11yfyf/fpv-analog-studio/releases`.

## Mettre à jour plus tard

1. Modifiez le numéro dans `fpv_studio/__init__.py` (ex. `1.0.1`).
2. `git add -A` → `git commit -m "fix: …"` → `git push`.
3. Recompilez (étape 5), puis `gh release create v1.0.1 FPVAnalogStudio-Windows.zip …` (étape 6).

## En cas de problème

| Symptôme | Solution |
|---|---|
| `git push` refusé : « push declined due to email privacy restrictions » | Refaire l'étape 2 (un commit utilise encore votre e-mail personnel). |
| `git push` refusé : « Updates were rejected » | Le dépôt GitHub n'était pas vierge : recréez-le sans README ni licence. |
| `gh: command not found` | `winget install GitHub.cli`, puis rouvrez PowerShell. |
| `gh release create` : HTTP 401 | `gh auth login` puis relancez la commande. |
| Upload de l'archive très long | Normal (~300 à 400 Mo) ; la limite GitHub est de 2 Go par fichier. |
