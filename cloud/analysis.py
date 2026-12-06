"""GridGuard cloud analytics: voltage correction, ML anomaly/state layer, rules, and perturbations."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np
from sklearn.ensemble import RandomForestClassifier
from sklearn.neighbors import LocalOutlierFactor

V_REF = 230.0

DEFAULT_P0 = {
    "kettle": 1500.0,
    "charger": 45.0,
}

DEFAULT_K = {
    "kettle": 2.0,   # Resistive heating element: P ~ V^2
    "charger": 0.1,  # Regulated SMPS: near constant-power over nominal voltage
}

DEFAULT_CYCLE_SAMPLES = {
    "kettle": 30,    # 30 samples (~60s at 2s/sample) nominal boil reference
    "charger": 45,   # 45 samples (~90s) nominal charge phase reference
}

CHARGER_IDLE_BASELINE_W = 1.5


@dataclass
class VoltageModel:
    appliance: str
    v_ref: float
    p0: float
    k: float
    sample_count: int
    fitted: bool


def fit_voltage_model(
    readings: list[dict[str, Any]],
    appliance: str,
    v_ref: float = V_REF,
) -> VoltageModel:
    """Fit ln(P) = ln(P0) + k * ln(V / V_ref) on active normal-range samples."""
    active = [
        r
        for r in readings
        if r.get("ok", 1)
        and (r.get("voltage") or 0.0) > 50.0
        and (r.get("power") or 0.0) > 10.0
    ]

    if not active:
        return VoltageModel(
            appliance=appliance,
            v_ref=v_ref,
            p0=DEFAULT_P0.get(appliance, 100.0),
            k=DEFAULT_K.get(appliance, 1.0),
            sample_count=0,
            fitted=False,
        )

    voltages = np.array([float(r["voltage"]) for r in active], dtype=float)
    powers = np.array([float(r["power"]) for r in active], dtype=float)

    # Fit k only when we have enough active samples and genuine voltage variation
    if len(active) >= 5 and float(np.std(voltages)) >= 1.5:
        x = np.log(voltages / v_ref)
        y = np.log(powers)
        slope, intercept = np.polyfit(x, y, 1)
        # Clamp k to physically plausible bounds [-0.5, 2.5]
        k = float(np.clip(slope, -0.5, 2.5))
        p0 = float(math.exp(intercept))
        return VoltageModel(
            appliance=appliance,
            v_ref=v_ref,
            p0=round(p0, 2),
            k=round(k, 3),
            sample_count=len(active),
            fitted=True,
        )

    k = DEFAULT_K.get(appliance, 1.0)
    corrected = powers * np.power(v_ref / voltages, k)
    p0 = float(np.median(corrected))
    return VoltageModel(
        appliance=appliance,
        v_ref=v_ref,
        p0=round(p0, 2),
        k=k,
        sample_count=len(active),
        fitted=False,
    )


def apply_voltage_correction(
    voltage: float, power: float, model: VoltageModel
) -> tuple[float, float, float, float]:
    """Return (corrected_power, expected_power, raw_residual, corrected_residual)."""
    if voltage <= 1.0:
        return power, model.p0, power - model.p0, power - model.p0
    ratio = model.v_ref / voltage
    corrected_power = power * (ratio ** model.k)
    expected_power = model.p0 * ((voltage / model.v_ref) ** model.k)
    raw_residual = power - model.p0
    corrected_residual = corrected_power - model.p0
    return (
        round(corrected_power, 2),
        round(expected_power, 2),
        round(raw_residual, 2),
        round(corrected_residual, 2),
    )


def _build_state_classifier(history: list[dict[str, Any]]) -> RandomForestClassifier:
    """Train a lightweight RandomForest classifier on reference + live appliance profiles."""
    rng = np.random.default_rng(42)

    # Bootstrapped physical priors: [power, current, pf]
    x_rows: list[list[float]] = []
    y_labels: list[str] = []

    for _ in range(30):
        # Idle / standby
        p_idle = rng.uniform(0.0, 2.2)
        x_rows.append([p_idle, p_idle / 230.0, rng.uniform(0.0, 0.35)])
        y_labels.append("idle")

        # Laptop charger (SMPS: 12W - 150W, PF ~ 0.40 - 0.85)
        p_chg = rng.uniform(12.0, 150.0)
        pf_chg = rng.uniform(0.40, 0.85)
        x_rows.append([p_chg, p_chg / (230.0 * pf_chg), pf_chg])
        y_labels.append("charger")

        # Electric kettle (resistive: 600W - 2200W, PF ~ 0.96 - 1.00)
        p_ket = rng.uniform(600.0, 2200.0)
        pf_ket = rng.uniform(0.96, 1.0)
        x_rows.append([p_ket, p_ket / (230.0 * pf_ket), pf_ket])
        y_labels.append("kettle")

    # Augment only with physically consistent live readings so old mislabeled rows cannot poison training
    for r in history[-200:]:
        p = float(r.get("power") or 0.0)
        c = float(r.get("current") or 0.0)
        pf = float(r.get("pf") or 0.0)
        label = str(r.get("appliance") or "")
        if p < 2.5:
            x_rows.append([p, c, pf])
            y_labels.append("idle")
        elif label == "charger" and 4.5 <= p < 250.0:
            x_rows.append([p, c, pf])
            y_labels.append("charger")
        elif label == "kettle" and p >= 300.0:
            x_rows.append([p, c, pf])
            y_labels.append("kettle")

    clf = RandomForestClassifier(n_estimators=40, max_depth=5, random_state=42)
    clf.fit(np.array(x_rows, dtype=float), np.array(y_labels))
    return clf


def detect_appliance(
    reading: dict[str, Any],
    history: list[dict[str, Any]],
    fallback_appliance: str = "charger",
) -> tuple[str, str]:
    """Automatically detect whether a reading belongs to 'kettle' or 'charger'.

    Returns (appliance, ml_state_label).
    """
    power = float(reading.get("power") or 0.0)
    current = float(reading.get("current") or 0.0)
    pf = float(reading.get("pf") or 0.0)

    clf = _build_state_classifier(history)
    ml_label = str(clf.predict(np.array([[power, current, pf]], dtype=float))[0])

    if power >= 300.0:
        return "kettle", ml_label
    if power >= 4.5:
        if ml_label == "kettle" and power >= 200.0 and pf >= 0.90:
            return "kettle", ml_label
        return "charger", ml_label
    # Standby / idle: keep whichever appliance was last detected on the node
    return (fallback_appliance if fallback_appliance in {"kettle", "charger"} else "charger"), ml_label


XAI_FEATURES = ("corrected_power", "pf", "apparent_va")
XAI_FEATURE_LABELS = {
    "corrected_power": "Corrected Power (W)",
    "pf": "Power Factor (PF)",
    "apparent_va": "Apparent Power (VA)",
}


@dataclass
class MLLayerBundle:
    classifier: RandomForestClassifier
    means: np.ndarray | None
    scales: np.ndarray | None
    detector: LocalOutlierFactor | None
    background_raw: np.ndarray | None
    baseline_medians: tuple[float, float, float] | None


def _scale_features(feats: np.ndarray, means: np.ndarray, scales: np.ndarray) -> np.ndarray:
    return (feats - means) / scales


def fit_ml_bundle(
    history: list[dict[str, Any]],
    appliance: str,
) -> MLLayerBundle:
    """Fit state classifier and voltage-invariant IsolationForest once for a batch/request."""
    clf = _build_state_classifier(history)

    active_hist = [
        r
        for r in history
        if r.get("ok", 1)
        and (r.get("power") or 0.0) > 10.0
        and r.get("appliance") == appliance
        and not r.get("ml_anomaly")
    ]

    if len(active_hist) < 15:
        return MLLayerBundle(
            classifier=clf,
            means=None,
            scales=None,
            detector=None,
            background_raw=None,
            baseline_medians=None,
        )

    # Use voltage-invariant features [corrected_power, pf, apparent_va]
    # so supply voltage swings do not trigger false boundary anomalies while
    # power-factor / reactive-load faults stand out across both PF and VA.
    feats = np.array(
        [
            [
                float(r.get("corrected_power") or r["power"]),
                float(r.get("pf") or 0.0),
                float(r.get("corrected_power") or r["power"]) / max(float(r.get("pf") or 0.0), 0.05),
            ]
            for r in active_hist[-250:]
        ],
        dtype=float,
    )
    if float(np.std(feats[:, 1])) < 0.01:
        rng = np.random.default_rng(42)
        feats[:, 1] = np.clip(feats[:, 1] + rng.normal(0.0, 0.015, size=len(feats)), 0.05, 1.0)
        feats[:, 2] = feats[:, 0] / feats[:, 1]

    med_p = max(float(np.median(feats[:, 0])), 1.0)
    med_pf = float(np.median(feats[:, 1]))
    med_va = max(float(np.median(feats[:, 2])), 1.0)

    # Floor feature scales to physical measurement tolerance so sub-1% sensor noise
    # does not inflate Z-scores and trigger false IsolationForest tail flags.
    means = np.mean(feats, axis=0)
    raw_stds = np.std(feats, axis=0)
    scales = np.maximum(raw_stds, np.array([0.03 * med_p, 0.04, 0.04 * med_va], dtype=float))

    x_scaled = _scale_features(feats, means, scales)
    n_neighbors = max(5, min(12, len(x_scaled) - 1))
    detector = LocalOutlierFactor(n_neighbors=n_neighbors, novelty=True, contamination=0.01)
    detector.fit(x_scaled)

    # Sample up to 24 representative normal rows as the Shapley background distribution
    step = max(1, len(feats) // 24)
    bg = feats[::step][:24]
    medians = (med_p, med_pf, med_va)
    return MLLayerBundle(
        classifier=clf,
        means=means,
        scales=scales,
        detector=detector,
        background_raw=bg,
        baseline_medians=medians,
    )


def _lof_to_prob(decision_scores: np.ndarray) -> np.ndarray:
    """Map LOF decision_function (>0 normal, <0 anomaly) into (0, 1) anomaly probability."""
    clipped = np.clip(decision_scores * 1.5, -20.0, 20.0)
    return 1.0 / (1.0 + np.exp(clipped))


def compute_exact_shapley(
    bundle: MLLayerBundle,
    x_vec: np.ndarray,
    model: VoltageModel,
) -> list[dict[str, Any]]:
    """Compute exact 3-feature Shapley values for the LOF anomaly detector score.

    Uses exact enumeration over all 2^3 = 8 feature coalitions against the empirical
    normal baseline background distribution.
    """
    if (
        bundle.detector is None
        or bundle.means is None
        or bundle.scales is None
        or bundle.background_raw is None
        or bundle.baseline_medians is None
    ):
        # Cold-start linear attribution before 15 normal active samples exist
        p0 = max(model.p0, 1.0)
        p_corr = float(x_vec[0])
        pf_val = float(x_vec[1])
        va_val = float(x_vec[2])
        ref_pf = 0.98 if model.appliance == "kettle" else 0.40
        ref_va = p0 / ref_pf
        diffs = [
            abs(p_corr - p0) / p0,
            abs(pf_val - ref_pf) / max(ref_pf, 0.1),
            abs(va_val - ref_va) / max(ref_va, 1.0),
        ]
        total = sum(diffs) or 1.0
        baselines = [p0, ref_pf, ref_va]
        out: list[dict[str, Any]] = []
        for idx, name in enumerate(XAI_FEATURES):
            phi = round(diffs[idx] * 0.5, 4)
            out.append(
                {
                    "feature": name,
                    "label": XAI_FEATURE_LABELS[name],
                    "value": round(float(x_vec[idx]), 3),
                    "baseline": round(float(baselines[idx]), 3),
                    "phi": phi,
                    "share_pct": round(100.0 * diffs[idx] / total, 1),
                }
            )
        out.sort(key=lambda item: abs(item["phi"]), reverse=True)
        return out

    bg = bundle.background_raw
    b_len = len(bg)
    # Build all 8 coalition matrices stacked into a single batch for fast vectorized scoring
    coalitions = list(range(8))
    blocks: list[np.ndarray] = []
    for mask in coalitions:
        block = bg.copy()
        for j in range(3):
            if mask & (1 << j):
                block[:, j] = x_vec[j]
        blocks.append(block)

    stacked = np.vstack(blocks)
    raw_df = bundle.detector.decision_function(_scale_features(stacked, bundle.means, bundle.scales))
    scores = _lof_to_prob(raw_df)
    v_coal = [float(np.mean(scores[m * b_len : (m + 1) * b_len])) for m in coalitions]

    # Exact Shapley weights for M = 3: |S|! * (3 - |S| - 1)! / 3!
    phis: list[float] = []
    for j in range(3):
        phi_j = 0.0
        for mask in range(8):
            if mask & (1 << j):
                continue
            s_size = bin(mask).count("1")
            weight = (math.factorial(s_size) * math.factorial(2 - s_size)) / 6.0
            phi_j += weight * (v_coal[mask | (1 << j)] - v_coal[mask])
        phis.append(phi_j)

    abs_sum = sum(abs(p) for p in phis) or 1.0
    medians = bundle.baseline_medians
    attributions: list[dict[str, Any]] = []
    for j, name in enumerate(XAI_FEATURES):
        attributions.append(
            {
                "feature": name,
                "label": XAI_FEATURE_LABELS[name],
                "value": round(float(x_vec[j]), 3),
                "baseline": round(float(medians[j]), 3),
                "phi": round(float(phis[j]), 4),
                "share_pct": round(100.0 * abs(phis[j]) / abs_sum, 1),
            }
        )
    attributions.sort(key=lambda item: abs(item["phi"]), reverse=True)
    return attributions


def run_ml_layer(
    reading: dict[str, Any],
    history: list[dict[str, Any]],
    model: VoltageModel,
    corrected_power: float,
    bundle: MLLayerBundle | None = None,
) -> tuple[str, float, bool]:
    """Run state classification + IsolationForest anomaly detection.

    Returns (ml_label, ml_score_0_to_1, ml_anomaly).
    """
    power = float(reading.get("power") or 0.0)
    current = float(reading.get("current") or 0.0)
    pf = float(reading.get("pf") or 0.0)

    if bundle is None:
        bundle = fit_ml_bundle(history, model.appliance)

    ml_label = str(bundle.classifier.predict(np.array([[power, current, pf]], dtype=float))[0])

    if power < 4.5:
        return ml_label, 0.05, False

    if model.appliance == "charger" and 4.5 <= power <= 12.0:
        # Elevated standby relative to normal charger standby (~1.5 W)
        return ml_label, 0.88, True

    if bundle.detector is not None and bundle.means is not None and bundle.scales is not None:
        apparent_va = corrected_power / max(pf, 0.05)
        point = _scale_features(np.array([[corrected_power, pf, apparent_va]], dtype=float), bundle.means, bundle.scales)
        pred = int(bundle.detector.predict(point)[0])  # -1 = anomaly, 1 = normal
        raw_df = float(bundle.detector.decision_function(point)[0])
        score = float(_lof_to_prob(np.array([raw_df]))[0])
        return ml_label, round(score, 3), (pred == -1)

    # Cold-start statistical fallback when <15 active readings exist
    rel_err = abs(corrected_power - model.p0) / max(model.p0, 1.0)
    score = float(np.clip(rel_err / 0.15, 0.0, 1.0))
    return ml_label, round(score, 3), (rel_err >= 0.10)


def explain_with_exai(
    reading: dict[str, Any],
    model: VoltageModel,
    corrected_power: float,
    ml_label: str,
    ml_score: float,
    ml_anomaly: bool,
    bundle: MLLayerBundle | None = None,
    active_run_length: int = 1,
    nominal_run_length: int | None = None,
) -> tuple[str, str, list[dict[str, Any]], str]:
    """Generate EXAI explanation via exact Shapley attribution and voltage counterfactuals.

    Returns (xai_tag, explanation_text, shapley_attributions, severity).
    """
    if not reading.get("ok", True):
        return (
            "XAI_NODE_READ_ERROR",
            "PZEM sensor read failed (NaN); check AC mains supply or UART wiring.",
            [],
            "error",
        )

    voltage = float(reading.get("voltage") or 0.0)
    power = float(reading.get("power") or 0.0)
    pf = float(reading.get("pf") or 0.0)
    p0 = max(model.p0, 1.0)

    # Standby / elevated idle regime
    if power < 4.5:
        attrs = [
            {
                "feature": "corrected_power",
                "label": XAI_FEATURE_LABELS["corrected_power"],
                "value": round(power, 3),
                "baseline": CHARGER_IDLE_BASELINE_W,
                "phi": 0.0,
                "share_pct": 100.0,
            }
        ]
        return (
            "XAI_IDLE_STANDBY",
            f"Standby regime ({power:.2f} W at {voltage:.1f} V); ML state='{ml_label}' (score {ml_score:.2f}).",
            attrs,
            "info",
        )

    if model.appliance == "charger" and 4.5 <= power <= 12.0:
        z_idle = (power - CHARGER_IDLE_BASELINE_W) / 0.5
        attrs = [
            {
                "feature": "corrected_power",
                "label": XAI_FEATURE_LABELS["corrected_power"],
                "value": round(power, 3),
                "baseline": CHARGER_IDLE_BASELINE_W,
                "phi": round(min(z_idle * 0.08, 0.9), 4),
                "share_pct": 100.0,
            }
        ]
        return (
            "XAI_ANOMALY_CHARGER_IDLE",
            (
                f"EXAI detected standby anomaly (score {ml_score:.2f}, z={z_idle:+.1f}). "
                f"Primary driver: Corrected Power ({power:.1f} W vs standby baseline {CHARGER_IDLE_BASELINE_W:.1f} W)."
            ),
            attrs,
            "alert",
        )

    apparent_va = corrected_power / max(pf, 0.05)
    x_vec = np.array([corrected_power, pf, apparent_va], dtype=float)
    if bundle is None:
        bundle = MLLayerBundle(classifier=None, means=None, scales=None, detector=None, background_raw=None, baseline_medians=None)  # type: ignore[arg-type]
    attributions = compute_exact_shapley(bundle, x_vec, model)

    top = attributions[0]
    second = attributions[1] if len(attributions) > 1 else None
    driver_summary = f"{top['label']} (phi={top['phi']:+.3f}, {top['share_pct']:.0f}% share: {top['value']:.2f} vs base {top['baseline']:.2f})"
    if second and abs(second["phi"]) > 0.01:
        driver_summary += f"; {second['label']} (phi={second['phi']:+.3f}, {second['share_pct']:.0f}%)"

    # Voltage counterfactual contribution: how much raw power shifted due to V != V_ref
    dv_watts = power - corrected_power
    raw_pct = (power - p0) / p0
    corr_pct = (corrected_power - p0) / p0
    nominal_len = nominal_run_length or DEFAULT_CYCLE_SAMPLES.get(model.appliance, 30)
    duration_exceeded = active_run_length >= int(round(nominal_len * 1.15))

    if ml_anomaly:
        if top["feature"] == "corrected_power":
            if corrected_power >= p0:
                tag = "XAI_ANOMALY_POWER_SURGE"
            else:
                tag = "XAI_ANOMALY_POWER_DROP"
        elif top["feature"] in {"pf", "apparent_va"}:
            tag = "XAI_ANOMALY_PF_REACTIVE"
        else:
            tag = "XAI_ANOMALY_MULTIVARIATE"

        return (
            tag,
            f"EXAI anomaly detected (score {ml_score:.2f}). Top Shapley drivers: {driver_summary}.",
            attributions,
            "alert",
        )

    if duration_exceeded:
        return (
            "XAI_ANOMALY_DURATION_DRIFT",
            (
                f"EXAI cycle-duration drift: active run ({active_run_length} samples) exceeds "
                f"nominal cycle ({nominal_len} samples) by >=15%. Instantaneous features normal (score {ml_score:.2f})."
            ),
            attributions,
            "alert",
        )

    # Normal on the voltage-invariant manifold, with noticeable supply-voltage counterfactual shift
    if abs(raw_pct) >= 0.06 and abs(corr_pct) < 0.08:
        direction = "rose" if dv_watts >= 0 else "dipped"
        return (
            "XAI_VOLTAGE_COUNTERFACTUAL_NORMAL",
            (
                f"Normal {model.appliance} (ML score {ml_score:.2f}). Voltage counterfactual explains {dv_watts:+.1f} W "
                f"({raw_pct * 100:+.1f}% raw shift at {voltage:.1f} V vs {model.v_ref:.0f} V); "
                f"voltage-corrected power ({corrected_power:.1f} W) matches baseline ({p0:.1f} W)."
            ),
            attributions,
            "info",
        )

    return (
        "XAI_NORMAL_OPERATION",
        (
            f"Normal {model.appliance} operation (ML score {ml_score:.2f}, state='{ml_label}'). "
            f"Shapley attributions within baseline manifold ({driver_summary})."
        ),
        attributions,
        "ok",
    )


def build_synthetic_baseline_runs() -> dict[str, list[dict[str, Any]]]:
    """Generate clean reference kettle & charger recordings across realistic voltage swings."""
    rng = np.random.default_rng(7)
    kettle_run: list[dict[str, Any]] = []
    voltages_k = np.linspace(214.0, 246.0, DEFAULT_CYCLE_SAMPLES["kettle"])
    for idx, v in enumerate(voltages_k):
        p = 1500.0 * ((v / V_REF) ** 2.0) + float(rng.normal(0.0, 6.0))
        kettle_run.append(
            {
                "seq": idx + 1,
                "ok": True,
                "appliance": "kettle",
                "voltage": round(float(v), 2),
                "current": round(p / v, 3),
                "power": round(p, 2),
                "pf": 0.99,
            }
        )

    charger_run: list[dict[str, Any]] = []
    voltages_c = np.linspace(214.0, 246.0, DEFAULT_CYCLE_SAMPLES["charger"])
    for idx, v in enumerate(voltages_c):
        if idx < 35:
            p = 45.0 * ((v / V_REF) ** 0.1) + float(rng.normal(0.0, 0.4))
            pf = 0.62
        else:
            p = CHARGER_IDLE_BASELINE_W + float(rng.normal(0.0, 0.15))
            pf = 0.20
        charger_run.append(
            {
                "seq": idx + 1,
                "ok": True,
                "appliance": "charger",
                "voltage": round(float(v), 2),
                "current": round(p / (v * max(pf, 0.1)), 3),
                "power": round(max(p, 0.2), 2),
                "pf": pf,
            }
        )

    return {"kettle": kettle_run, "charger": charger_run}


def evaluate_perturbations(
    recorded_kettle: list[dict[str, Any]] | None = None,
    recorded_charger: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Evaluate raw-power vs voltage-corrected + EXAI pipeline on the proposal's fixed manifest."""
    synth = build_synthetic_baseline_runs()
    clean_k = [r for r in (recorded_kettle or []) if not r.get("ml_anomaly")]
    clean_c = [r for r in (recorded_charger or []) if not r.get("ml_anomaly")]
    use_recorded_k = len(clean_k) >= 15
    use_recorded_c = len(clean_c) >= 15

    kettle_base = clean_k if use_recorded_k else synth["kettle"]
    charger_base = clean_c if use_recorded_c else synth["charger"]

    k_model = fit_voltage_model(kettle_base, "kettle")
    c_model = fit_voltage_model(charger_base, "charger")

    manifest = [
        {
            "case_id": "normal_voltage_swing",
            "appliance": "kettle",
            "description": "Unperturbed kettle run across supply voltage variation (checks false alerts)",
            "expected_rule": "XAI_NORMAL_OPERATION",
            "is_fault": False,
        },
        {
            "case_id": "power_plus_10",
            "appliance": "kettle",
            "description": "Active power shifted by +10%",
            "expected_rule": "XAI_ANOMALY_POWER_SURGE",
            "is_fault": True,
        },
        {
            "case_id": "power_minus_10",
            "appliance": "kettle",
            "description": "Active power shifted by -10%",
            "expected_rule": "XAI_ANOMALY_POWER_DROP",
            "is_fault": True,
        },
        {
            "case_id": "duration_plus_20",
            "appliance": "kettle",
            "description": "Operation duration stretched by +20%",
            "expected_rule": "XAI_ANOMALY_DURATION_DRIFT",
            "is_fault": True,
        },
        {
            "case_id": "charger_idle_plus_5w",
            "appliance": "charger",
            "description": "Charger idle baseline raised by +5 W",
            "expected_rule": "XAI_ANOMALY_CHARGER_IDLE",
            "is_fault": True,
        },
    ]

    results: list[dict[str, Any]] = []
    for entry in manifest:
        case_id = entry["case_id"]
        appliance = entry["appliance"]
        base = kettle_base if appliance == "kettle" else charger_base
        model = k_model if appliance == "kettle" else c_model

        perturbed = [dict(r) for r in base]
        if case_id == "power_plus_10":
            for r in perturbed:
                if (r.get("power") or 0.0) > 10.0:
                    r["power"] = round(float(r["power"]) * 1.10, 2)
        elif case_id == "power_minus_10":
            for r in perturbed:
                if (r.get("power") or 0.0) > 10.0:
                    r["power"] = round(float(r["power"]) * 0.90, 2)
        elif case_id == "duration_plus_20":
            extra = max(1, int(round(len(perturbed) * 0.20)))
            tail = [dict(perturbed[-1]) for _ in range(extra)]
            perturbed.extend(tail)
        elif case_id == "charger_idle_plus_5w":
            had_idle = False
            for r in perturbed:
                if (r.get("power") or 0.0) < 4.5:
                    had_idle = True
                    r["power"] = round(float(r["power"]) + 5.0, 2)
            if not had_idle:
                for idx in range(5):
                    perturbed.append(
                        {
                            "seq": len(perturbed) + idx + 1,
                            "ok": True,
                            "appliance": "charger",
                            "voltage": V_REF,
                            "current": 0.03,
                            "power": round(CHARGER_IDLE_BASELINE_W + 5.0, 2),
                            "pf": 0.25,
                        }
                    )

        raw_alerts = 0
        corr_alerts = 0
        raw_res_list: list[float] = []
        corr_res_list: list[float] = []
        fired_alert_tags: list[str] = []
        active_len = 0

        enriched_base: list[dict[str, Any]] = []
        for b in base:
            bc = dict(b)
            if bc.get("corrected_power") is None:
                c_p, _, _, _ = apply_voltage_correction(
                    float(bc.get("voltage") or V_REF),
                    float(bc.get("power") or 0.0),
                    model,
                )
                bc["corrected_power"] = c_p
            enriched_base.append(bc)
        ml_bundle = fit_ml_bundle(enriched_base, appliance)

        nominal_len = max(1, sum(1 for b in base if (b.get("power") or 0.0) >= 4.5))

        for r in perturbed:
            v = float(r.get("voltage") or V_REF)
            p = float(r.get("power") or 0.0)
            if p >= 4.5:
                active_len += 1
            corr_p, _, raw_res, corr_res = apply_voltage_correction(v, p, model)

            if p >= 10.0:
                raw_res_list.append(abs(raw_res))
                corr_res_list.append(abs(corr_res))
                if abs(raw_res) / max(model.p0, 1.0) >= 0.07:
                    raw_alerts += 1

            ml_label, ml_score, ml_anom = run_ml_layer(
                r, enriched_base, model, corr_p, bundle=ml_bundle
            )
            xai_tag, _, _, severity = explain_with_exai(
                r,
                model,
                corr_p,
                ml_label,
                ml_score,
                ml_anom,
                bundle=ml_bundle,
                active_run_length=active_len,
                nominal_run_length=nominal_len,
            )
            if severity == "alert":
                corr_alerts += 1
                fired_alert_tags.append(xai_tag)

        expected = entry["expected_rule"]
        if expected == "XAI_NORMAL_OPERATION":
            matched = corr_alerts == 0
            observed_rule = "XAI_NORMAL_OPERATION" if matched else fired_alert_tags[0]
        else:
            matched = expected in fired_alert_tags
            observed_rule = expected if matched else (fired_alert_tags[-1] if fired_alert_tags else "XAI_NORMAL_OPERATION")

        results.append(
            {
                "case_id": case_id,
                "appliance": appliance,
                "description": entry["description"],
                "is_fault": entry["is_fault"],
                "samples": len(perturbed),
                "mean_abs_raw_residual_w": round(float(np.mean(raw_res_list)) if raw_res_list else 0.0, 2),
                "mean_abs_corrected_residual_w": round(float(np.mean(corr_res_list)) if corr_res_list else 0.0, 2),
                "raw_alerts": raw_alerts,
                "corrected_alerts": corr_alerts,
                "raw_false_alerts": raw_alerts if not entry["is_fault"] else 0,
                "corrected_false_alerts": corr_alerts if not entry["is_fault"] else 0,
                "expected_rule": expected,
                "observed_rule": observed_rule,
                "rule_consistent": matched,
            }
        )

    return {
        "data_source": {
            "kettle": "recorded" if use_recorded_k else "synthetic_baseline",
            "charger": "recorded" if use_recorded_c else "synthetic_baseline",
        },
        "models": {
            "kettle": {"p0": k_model.p0, "k": k_model.k, "v_ref": k_model.v_ref, "fitted": k_model.fitted},
            "charger": {"p0": c_model.p0, "k": c_model.k, "v_ref": c_model.v_ref, "fitted": c_model.fitted},
        },
        "cases": results,
    }
