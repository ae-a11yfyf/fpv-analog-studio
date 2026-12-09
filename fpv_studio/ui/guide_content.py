"""Module 4 — contenu du guide (HTML Qt) : branchement, Mode Race, Studio, impact système."""

from __future__ import annotations

_STEP = ("<div style='margin:4px 0 8px 0'><b style='color:#A8865A'>{n}.</b> <b>{title}</b><br>"
         "<span style='color:#4A4842'>{body}</span></div>")


def _steps(items: list[tuple[str, str]]) -> str:
    return "".join(_STEP.format(n=i + 1, title=t, body=b) for i, (t, b) in enumerate(items))


HARDWARE = _steps([
    ("Sortie vidéo du masque",
     "Sur le Skyzone SJ-V01, repérez la prise jack 3,5&nbsp;mm <b>AV OUT</b>. Allumez le masque et calez-le "
     "sur le canal de votre drone : la sortie AV recopie ce que vous voyez dans les écrans."),
    ("Câble jack 4 pôles → 3 RCA mâles",
     "Utilisez un câble <b>TRRS (4 pôles)</b> vers 3 RCA (jaune / rouge / blanc). Le câblage des jacks n'est "
     "pas normalisé : si l'image n'apparaît pas, <b>testez successivement les fiches jaune, rouge puis "
     "blanche</b> sur l'entrée vidéo de la clé — la bonne fiche est souvent la rouge sur les câbles de "
     "caméscope. Les deux autres portent l'audio (facultatif)."),
    ("Clé d'acquisition vidéo USB",
     "Branchez la fiche vidéo sur l'entrée <b>CVBS/Vidéo</b> de la clé (type MS2109/UVC), puis la clé sur un "
     "port <b>USB 3 direct</b> (évitez les hubs). Aucun pilote n'est nécessaire : elle est vue comme une webcam."),
    ("Vérification dans Windows",
     "Ouvrez l'application <b>Caméra</b> de Windows ou le <b>Gestionnaire de périphériques → Caméras</b> : la "
     "clé doit apparaître (ex. « USB Video », « AV TO USB2.0 »). Fermez toute autre application qui l'utilise."),
    ("Dans FPV Analog Studio",
     "Cliquez sur <b>⟳ Rafraîchir</b>, choisissez la clé, puis le standard <b>PAL</b> (Europe, 720x576) ou "
     "<b>NTSC</b> (720x480) selon votre caméra. La « Mire de test » permet de tout essayer sans matériel."),
])

RACE = _steps([
    ("Préparer la porte",
     "Choisissez une porte / un cerceau d'une <b>couleur franche absente du décor</b> : orange fluo, rose ou "
     "bleu vif en intérieur. Évitez le rouge si le sol est en parquet, le vert en extérieur."),
    ("Éclairer correctement",
     "Éclairage <b>homogène et constant</b> (pas de contre-jour). Une bande LED colorée sur la porte rend la "
     "détection quasi parfaite, même avec la compression analogique."),
    ("Sélectionner la couleur",
     "Activez l'Option B, cliquez sur <b>🎯 Couleur cible</b> puis sur la porte <b>à l'écran</b>, drone posé "
     "face à elle. La pastille montre la couleur retenue. Optionnel : <b>▭ Zone</b> pour limiter l'analyse "
     "au centre de l'image (ignore les autres portes sur les côtés)."),
    ("Régler les seuils",
     "Observez la jauge « Couverture » en approchant : le <b>seuil d'approche</b> doit être dépassé juste avant "
     "le passage (typiquement 15–30&nbsp;%), le <b>seuil de passage</b> doit rester sous la couverture normale "
     "du décor (2–8&nbsp;%). Le passage est validé quand la porte <b>disparaît</b> de l'image."),
    ("Éviter les faux déclenchements",
     "Réglez un <b>tour minimum</b> réaliste (ex. 4&nbsp;s). La neige et les images sans signal sont ignorées "
     "automatiquement. Si une rafale de parasites colore l'image, réduisez la <b>tolérance de teinte</b> "
     "et augmentez le seuil d'approche."),
])

STUDIO = _steps([
    ("Choisir la bonne cadence",
     "Un DVR analogique contient 25 images réelles/s (50 trames). <b>60 FPS</b> donne un rendu fluide naturel ; "
     "<b>120 FPS</b> est idéal pour un <b>ralenti 0.5x</b> lisse (sortie à 60 images utiles)."),
    ("Limiter les artefacts sur les mouvements rapides",
     "Les flips et rolls FPV dépassent la zone de recherche de l'estimateur : utilisez « <b>Qualité max</b> » "
     "(recherche 64 px, AOBMC). Baissez le <b>seuil de coupure</b> (5–6) pour que l'interpolation se désactive "
     "sur les mouvements violents et les glitchs au lieu de produire des « déformations »."),
    ("Toujours restaurer avant d'interpoler",
     "Le pipeline désentrelace et débruite <b>avant</b> l'interpolation : la neige analogique trompe "
     "l'estimation de mouvement. Gardez <b>mpdecimate</b> actif : il supprime les images dupliquées par la clé "
     "pour que les images générées soient correctement réparties dans le temps."),
    ("Découper avant de rendre",
     "Placez les marqueurs <b>[ Début</b> / <b>Fin ]</b> sur la frise : l'interpolation est coûteuse "
     "(≈ 0.3–1x temps réel en 576p sur un CPU 8 cœurs), ne rendez que les meilleurs passages."),
    ("RIFE (optionnel)",
     "Copiez <code>rife-ncnn-vulkan.exe</code> et son dossier de modèles <code>rife-v4.x</code> dans "
     "<code>tools/rife/</code> : le moteur « RIFE IA » apparaît. Résultat supérieur sur les mouvements "
     "complexes, calcul sur GPU, mais beaucoup d'espace disque temporaire."),
])

_ROWS = [
    ("Live brut", "~5–15 ms (clé USB)", "Négligeable", "Toujours"),
    ("Désentrelacement + Netteté live", "+2 à 5 ms", "Faible", "Recommandé"),
    ("CLAHE + débruitage live", "+1 à 3 ms", "Faible", "Selon la lumière"),
    ("Option A — OCR batterie", "+5 à 15 ms*", "Modérée", "Entraînement intérieur"),
    ("Option B — Mode Race", "+5 à 15 ms*", "Modérée", "Entraînement intérieur"),
    ("Enregistrement DVR", "0 ms (thread dédié)", "Faible à moyenne (x264) / ~0 (GPU)", "Disque : débit choisi"),
    ("Génération de frames (post-vol)", "0 ms en vol (différé)", "Très forte pendant le rendu", "Après le vol"),
]


def _impact_table() -> str:
    header = "".join(f"<th style='background:#F3EFEA;padding:6px 10px;text-align:left'>{h}</th>"
                     for h in ("Option", "Latence d'affichage", "Charge CPU / GPU", "Usage conseillé"))
    rows = "".join(
        "<tr>" + "".join(f"<td style='padding:6px 10px;border-top:1px solid #E5DFD6'>{cell}</td>" for cell in row) + "</tr>"
        for row in _ROWS)
    return (f"<table cellspacing='0' style='border:1px solid #E5DFD6'>{header}{rows}</table>"
            "<p style='color:#6F6B64'>* Valeurs prudentes : dans cette application, l'OCR et le Mode Race "
            "tournent dans leurs propres threads et analysent la <i>dernière</i> image disponible ; le retour "
            "vidéo n'attend jamais l'analyse. Le coût réel se traduit surtout en charge CPU (et peut ajouter "
            "quelques ms sur un PC portable saturé). Désactivez-les si vous cherchez la latence minimale. "
            "Le coût exact des filtres live est affiché en direct dans la carte « Filtres temps réel ».</p>")


SECTIONS: tuple[tuple[str, str], ...] = (
    ("1 · Branchement matériel pas-à-pas", HARDWARE),
    ("2 · Tutoriel Mode Race (Lap Timer)", RACE),
    ("3 · Tutoriel Génération de frames & Studio", STUDIO),
    ("4 · Impact sur les performances & la latence PC", _impact_table()),
)
