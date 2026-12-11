"""Moteur de décision : transforme l'analyse en paramètres de restauration dosés.

Principe « ne pas nuire » : chaque filtre n'est activé que si la mesure le justifie,
et sa force est proportionnelle au défaut constaté × l'intensité choisie
(curseur « Subtil → Cinéma », 0..100, 50 = dosage neutre recommandé).
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from .video_analysis import VideoAnalysis

SR_MODELS = {"realesr-animevideov3": 2, "realesrgan-x4plus": 4}

Point = tuple[float, float]


@dataclass(frozen=True)
class ProSettings:
    preset: str = "master"       # master | fluid | extreme
    intensity: int = 50          # 0 (subtil) .. 100 (cinéma)
    target_fps: int = 60
    slowmo: bool = False
    sr_model: str = "realesr-animevideov3"
    aspect: str = "4:3"

    @property
    def wants_rife(self) -> bool:
        return self.preset in ("fluid", "extreme")

    @property
    def wants_sr(self) -> bool:
        return self.preset == "extreme"


@dataclass(frozen=True)
class DenoiseParams:
    luma_temporal: float     # appliqué UNIQUEMENT dans les basses lumières (masque)
    chroma_spatial: float
    chroma_temporal: float
    shadow_full: int = 90    # luma 8 bits : débruitage luma complet en dessous
    shadow_none: int = 130   # … et nul au-dessus (transition douce)


@dataclass(frozen=True)
class RestorationPlan:
    deinterlace: bool
    parity: str
    denoise: DenoiseParams | None
    wb_gains: tuple[float, float, float] | None
    levels: tuple[float, float] | None   # (noir, blanc) d'entrée, 0..1
    curve: tuple[Point, ...] | None
    vibrance: float
    cas: float
    scdet_threshold: float
    sr_blend: float
    notes: tuple[str, ...]


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def intensity_scale(intensity: int) -> float:
    """0 → 0,5 (subtil) ; 50 → 1,0 ; 100 → 1,5 (cinéma)."""
    return 0.5 + _clamp(intensity, 0, 100) / 100.0


def denoise_need(analysis: VideoAnalysis) -> float:
    need = _clamp((analysis.noise - 2.5) / 5.0, 0.0, 1.0)
    if analysis.luma_mean < 0.32:  # vol sombre / intérieur : le grain monte dans les ombres
        need = max(need, 0.3)
    return need


def plan_denoise(analysis: VideoAnalysis, scale: float) -> DenoiseParams | None:
    need = denoise_need(analysis) * min(scale, 1.3)
    if need < 0.12:
        return None  # vidéo propre et lumineuse : 100 % des micro-détails préservés
    return DenoiseParams(
        luma_temporal=round(2.0 + 5.0 * need, 2),
        chroma_spatial=round(1.5 + 4.0 * need, 2),
        chroma_temporal=round(3.0 + 6.0 * need, 2),
    )


def plan_white_balance(analysis: VideoAnalysis, scale: float) -> tuple[float, float, float] | None:
    """Corrige UNIQUEMENT les dominantes verte ou jaune typiques des caméras analogiques.

    Une dominante bleue (ciel) ou rouge/magenta (coucher de soleil) est considérée comme
    naturelle et conservée.
    """
    _red, green, blue = analysis.wb_gains
    green_cast = green < 0.975   # trop de vert → gain vert < 1
    yellow_cast = blue > 1.025   # manque de bleu → gain bleu > 1
    if not (green_cast or yellow_cast):
        return None
    amount = min(1.0, 0.75 * scale)
    return tuple(round(_clamp(1.0 + (g - 1.0) * amount, 0.88, 1.15), 3) for g in analysis.wb_gains)  # type: ignore


def plan_levels(analysis: VideoAnalysis, scale: float) -> tuple[float, float] | None:
    """Points noir / blanc (appliqués par `colorlevels`, linéaire exact : aucune spline)."""
    strength = min(scale, 1.2)
    black = white = None
    if analysis.luma_p1 > 0.04 and analysis.clip_low < 0.01:  # noirs laiteux
        black = round(min(0.12, analysis.luma_p1 * 0.8 * strength), 3)
    if analysis.luma_p99 < 0.94 and analysis.clip_high < 0.005:  # blancs ternes
        white = round(1.0 - min(0.12, (1.0 - analysis.luma_p99) * 0.8 * strength), 3)
    if black is None and white is None:
        return None
    return (black or 0.0, white or 1.0)


_BUMP_NORM = 1.0 / (0.2 * 0.8 ** 4)  # y(1-y)^4 culmine à 0,2 ; y^4(1-y) à 0,8 (valeur 0,08192)


def tone_function(y: float, shadow_lift: float, highlight_drop: float) -> float:
    """Courbe lisse (aucun point anguleux) : bosse de débouchage centrée sur 0,2 et épaule
    descendante centrée sur 0,8. Amplitudes ≤ 0,07 → dérivée ≥ 0,69 : strictement croissante."""
    lift = shadow_lift * _BUMP_NORM * y * (1.0 - y) ** 4
    drop = highlight_drop * _BUMP_NORM * y ** 4 * (1.0 - y)
    return y + lift - drop


def plan_tone_curve(analysis: VideoAnalysis, scale: float) -> tuple[Point, ...] | None:
    """Débouchage des ombres et récupération douce des hautes lumières, échantillonnés finement
    (17 points d'une fonction lisse) pour que la spline de `curves` ne puisse pas osciller."""
    shadow = highlight = 0.0
    if analysis.clip_high > 0.01 or analysis.luma_p99 > 0.97:  # ciel brûlé
        highlight = _clamp(analysis.clip_high * 8 + 0.3, 0.0, 1.0) * min(scale, 1.4)
    if analysis.luma_mean < 0.38 or analysis.clip_low > 0.03:  # sous-bois
        shadow = _clamp((0.38 - analysis.luma_mean) * 4 + analysis.clip_low * 5, 0.0, 1.0) * min(scale, 1.4)
    lift, drop = 0.045 * shadow, 0.05 * highlight
    if lift < 0.004 and drop < 0.004:
        return None
    samples = [index / 16 for index in range(17)]
    points: list[Point] = []
    for x in samples:
        y = _clamp(tone_function(x, lift, drop), 0.0, 1.0)
        points.append((round(x, 4), round(max(y, points[-1][1] if points else 0.0), 4)))
    return tuple(points)


def plan_vibrance(analysis: VideoAnalysis, scale: float) -> float:
    dullness = _clamp((0.42 - analysis.saturation) / 0.42, 0.0, 1.0)
    return round(dullness * 0.35 * scale, 3)


def plan_cas(analysis: VideoAnalysis, scale: float, uses_sr: bool) -> float:
    detail_norm = _clamp((analysis.detail - 1.5) / 6.0, 0.0, 1.0)  # herbe / feuillage = détail élevé
    strength = (0.55 - 0.3 * detail_norm) * scale * (1.0 - 0.35 * denoise_need(analysis))
    if uses_sr:
        strength *= 0.6  # la super-résolution IA reconstruit déjà les contours
    return round(_clamp(strength, 0.1, 0.9), 3)


def plan_restoration(analysis: VideoAnalysis, settings: ProSettings, sr_available: bool = False,
                     rife_available: bool = True) -> RestorationPlan:
    scale = intensity_scale(settings.intensity)
    uses_sr = settings.wants_sr and sr_available
    plan = RestorationPlan(
        deinterlace=analysis.interlace.is_interlaced,
        parity=analysis.interlace.parity,
        denoise=plan_denoise(analysis, scale),
        wb_gains=plan_white_balance(analysis, scale),
        levels=plan_levels(analysis, scale),
        curve=plan_tone_curve(analysis, scale),
        vibrance=plan_vibrance(analysis, scale),
        cas=plan_cas(analysis, scale, uses_sr),
        scdet_threshold=round(_clamp(10.0 + analysis.motion * 0.4, 10.0, 25.0), 1),
        sr_blend=round(0.55 + 0.3 * _clamp(settings.intensity, 0, 100) / 100.0, 2),
        notes=(),
    )
    return replace(plan, notes=describe(analysis, plan, settings, uses_sr, settings.wants_rife and rife_available))


def _tone_note(plan: RestorationPlan) -> str:
    parts = []
    if plan.levels:
        parts.append(f"niveaux {plan.levels[0]:.2f} → {plan.levels[1]:.2f}")
    if plan.curve:
        parts.append("courbe douce ombres / hautes lumières")
    return "Exposition : " + ", ".join(parts) if parts else "Exposition correcte → tonalité inchangée"


def describe(analysis: VideoAnalysis, plan: RestorationPlan, settings: ProSettings, uses_sr: bool,
             uses_rife: bool) -> tuple[str, ...]:
    report = analysis.interlace
    lines = [
        (f"Entrelacement réel ({report.interlaced_ratio:.0%} des images, {plan.parity.upper()}) → bwdif"
         if plan.deinterlace else
         f"Progressif ({report.interlaced_ratio:.0%} entrelacé) → aucun désentrelacement, finesse verticale intacte"),
        (f"Bruit σ={analysis.noise:.1f}, luminosité {analysis.luma_mean:.0%} → débruitage temporel léger "
         f"(chroma + basses lumières seulement)" if plan.denoise else
         f"Bruit σ={analysis.noise:.1f}, luminosité {analysis.luma_mean:.0%} → aucun débruitage, micro-détails intacts"),
        (f"Dominante couleur corrigée (gains R/V/B {plan.wb_gains[0]:.2f} / {plan.wb_gains[1]:.2f} / "
         f"{plan.wb_gains[2]:.2f})" if plan.wb_gains else "Balance des blancs neutre → inchangée"),
        _tone_note(plan),
        (f"Vibrance sélective {plan.vibrance:.2f} (verts/jaunes fluo protégés)" if plan.vibrance >= 0.02
         else "Couleurs déjà riches → pas de vibrance"),
        f"Netteté CAS {plan.cas:.2f} (détail mesuré {analysis.detail:.1f})",
    ]
    if uses_rife:
        lines.append(f"RIFE → {settings.target_fps} FPS, coupures de scène détectées (scdet seuil "
                     f"{plan.scdet_threshold:.0f}) jamais interpolées")
    if uses_sr:
        lines.append(f"Super-résolution IA {settings.sr_model}, mélange {plan.sr_blend:.0%} avec Lanczos "
                     f"(pas d'effet plastique)")
    else:
        lines.append("Upscale 1080p Lanczos haute précision")
    return tuple(lines)
