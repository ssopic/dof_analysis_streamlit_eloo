"""
================================================================================
ELOO / CORINE / DGU DOF50 — STREAMLIT DASHBOARD (MOBILE & PC, LOW-RAM CLOUD)
================================================================================
Designed specifically for the free tier of Streamlit Community Cloud (1 GB RAM)
and effortless use on both smartphones (touch scroll / swipe) and desktop PCs:
  1. Collapsible Left Filter Tab (`st.sidebar`):
       - Interactive Black & White OpenStreetMap-derived Croatian county map
         (`geoBoundaries gbOpen HRV/ADM1`, ~60–220 KB GeoJSON, zero map tiles,
         zero Folium/PyDeck/Mapbox bloat, instant render, d3-geo CW winding).
       - 2-way synced `Županija` dropdown + cascading `Grad / Općina (JLS)` dropdown.
       - Shows ALL sites by default (including below-threshold sites and sites
        outside the PDF's 10-per-CORINE cap), with a 1-click toggle for exact
        CORINE-stratified PDF thresholds (`is_actionable_latest == True`).
      - Primary sorting by `Procijenjena aktivirana površina (m²)` or
        `Osjetljivost skenera`, plus collapsible optional minimum filters
        (`Min. osjetljivost skenera`, `Min. procijenjena površina`,
        `Smanjena površina`, `AW+SkyCLIP`, `CORINE`, `Vizualne varke`, search).
      - First-visit Terms of Use modal (`ELOO`, `DGU`, legal disclaimer, and
        Stage 2 coordinate-removal privacy notice).
         above its AerialWaste CAM heatmap) so RGB & CAM stay aligned on both PC
         (side-by-side grid) and phone (smooth horizontal touch-swipe gallery).
       - Two viewing modes: `Lista (pomicanje gore/dolje)` (batches of 1/3/5/8)
         and `1 po ekranu (listanje)` with large thumb-friendly Previous/Next buttons.
       - Lazy, bounded-cache Hugging Face image fetching + pure-NumPy `jet` CAM
         compositing matching `build_eloo_github_dataset.py` (no Matplotlib needed).
================================================================================
"""

import base64
import html
import io
import json
import math
import re
import urllib.parse
import urllib.request
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import requests
import streamlit as st
from PIL import Image


# ==============================================================================
# 1. PAGE CONFIG, EDITABLE LABELS & DATA ENDPOINTS
# ==============================================================================
st.set_page_config(
    page_title="ELOO • Pregled kandidatskih lokacija (RH)",
    page_icon="🇭🇷",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Data locations (automatically prefers compact Parquet if present, else CSV)
DATA_SEARCH_DIRS = [Path("./github_export"), Path(".")]
MASTER_FILES = ("eloo_clusters_master.parquet", "eloo_clusters_master.csv")
TIMELINE_FILES = ("eloo_clusters_timeline.parquet", "eloo_clusters_timeline.csv")
GEOJSON_FILE = "hrv_adm1_simplified.geojson"

# Hugging Face remote dataset endpoints (lazy on-demand loading)
SOURCE_IMAGES_REPO_ID = "SilvioS/eloo_corine_dgu_dof_images"
SCANS_REPO_ID = "SilvioS/eloo_corine_dgu_dof_RawScans"
REMOTE_PREFIX = "production_scans"

# Thumbnail resolution kept crisp on mobile Retina screens while staying light in RAM
THUMB_PX = 280
JPEG_QUALITY = 78
HTTP_TIMEOUT_SEC = 18

# Pure minimalist Black & White map styling (change SELECTED_COUNTY_COLOR to "#b91c1c" for red!)
SELECTED_COUNTY_COLOR = "#0f172a"

# Easily editable neutral Croatian UI labels (never breaks filtering/keys)
LABELS = {
    "app_title": "ELOO • Pregled kandidatskih lokacija",
    "app_subtitle": "DGU DOF50 (2017./2018. – 2025./2026.) • CORINE Land Cover • AerialWaste + SkyCLIP",
    "certainty": "Osjetljivost skenera",
    "above_thresh": "KANDIDAT ZA PROVJERU",
    "below_thresh": "Ispod praga",
    "divider_cam": "Karta fokusa modela (prikaz ispod)",
    "area_label": "Procijenjena aktivirana površina",
    "hotspots_label": "broj izdvojenih žarišta",
    "context_label": "Kontekst okoliša (SkyCLIP)",
    "legal_note": "Procjena nije pravni nalaz",
}

# Official ISO 3166-2:HR mapping for all 20 Croatian counties + Grad Zagreb
HR_COUNTY_ISO_TO_HR = {
    "HR-01": "Zagrebačka županija",
    "HR-02": "Krapinsko-zagorska županija",
    "HR-03": "Sisačko-moslavačka županija",
    "HR-04": "Karlovačka županija",
    "HR-05": "Varaždinska županija",
    "HR-06": "Koprivničko-križevačka županija",
    "HR-07": "Bjelovarsko-bilogorska županija",
    "HR-08": "Primorsko-goranska županija",
    "HR-09": "Ličko-senjska županija",
    "HR-10": "Virovitičko-podravska županija",
    "HR-11": "Požeško-slavonska županija",
    "HR-12": "Brodsko-posavska županija",
    "HR-13": "Zadarska županija",
    "HR-14": "Osječko-baranjska županija",
    "HR-15": "Šibensko-kninska županija",
    "HR-16": "Vukovarsko-srijemska županija",
    "HR-17": "Splitsko-dalmatinska županija",
    "HR-18": "Istarska županija",
    "HR-19": "Dubrovačko-neretvanska županija",
    "HR-20": "Međimurska županija",
    "HR-21": "Grad Zagreb",
}

HR_COUNTY_EN_TO_HR = {
    "zagreb county": "Zagrebačka županija",
    "krapina-zagorje": "Krapinsko-zagorska županija",
    "sisak-moslavina": "Sisačko-moslavačka županija",
    "karlovac": "Karlovačka županija",
    "varaždin": "Varaždinska županija",
    "varazdin": "Varaždinska županija",
    "koprivnica-križevci": "Koprivničko-križevačka županija",
    "koprivnica-krizevci": "Koprivničko-križevačka županija",
    "bjelovar-bilogora": "Bjelovarsko-bilogorska županija",
    "primorje-gorski kotar": "Primorsko-goranska županija",
    "lika-senj": "Ličko-senjska županija",
    "virovitica-podravina": "Virovitičko-podravska županija",
    "požega-slavonia": "Požeško-slavonska županija",
    "pozega-slavonia": "Požeško-slavonska županija",
    "brod-posavina": "Brodsko-posavska županija",
    "zadar": "Zadarska županija",
    "zadar county": "Zadarska županija",
    "osijek-baranja": "Osječko-baranjska županija",
    "šibenik-knin": "Šibensko-kninska županija",
    "sibenik-knin": "Šibensko-kninska županija",
    "ibenik-knin": "Šibensko-kninska županija",
    "vukovar-srijem": "Vukovarsko-srijemska županija",
    "split-dalmatia": "Splitsko-dalmatinska županija",
    "istria": "Istarska županija",
    "dubrovnik-neretva": "Dubrovačko-neretvanska županija",
    "međimurje": "Međimurska županija",
    "medjimurje": "Međimurska županija",
    "city of zagreb": "Grad Zagreb",
    "zagreb city": "Grad Zagreb",
}

COMMON_CONFOUNDER_TERMS = [
    "asfaltirana cesta",
    "parkiralište",
    "groblje / park",
    "industrijske hale i skladišta",
    "plastenici / staklenici",
    "željeznička pruga",
    "kamenolom / šljunčara",
    "prigradske obiteljske kuće",
    "stambene zgrade",
    "seosko naselje",
]


# ==============================================================================
# 2. RESPONSIVE MOBILE & PC CSS (PDF-STYLE SITE CARDS + TOUCH GALLERY)
# ==============================================================================
def inject_custom_css():
    """Injects lightweight responsive CSS ensuring clean PDF cards on PC and phone."""
    st.markdown(
        """<style>
.block-container {
    padding-top: 1.05rem !important;
    padding-bottom: 2.5rem !important;
    padding-left: 1rem !important;
    padding-right: 1rem !important;
    max-width: 1380px !important;
}
.eloo-topbar-accent {
    height: 4px;
    border-radius: 999px;
    background: linear-gradient(90deg, #b91c1c 0%, #b91c1c 28%, #0f172a 28%, #0f172a 100%);
    margin-bottom: 0.7rem;
}
.eloo-title {
    font-size: 1.38rem;
    font-weight: 800;
    letter-spacing: -0.02em;
    line-height: 1.2;
    margin: 0;
}
.eloo-subtitle {
    font-size: 0.85rem;
    opacity: 0.78;
    margin: 0.2rem 0 0.75rem 0;
}
.eloo-kpi-grid {
    display: grid;
    grid-template-columns: repeat(4, minmax(0, 1fr));
    gap: 10px;
    margin-bottom: 0.85rem;
}
.eloo-kpi-card {
    background: #f8fafc;
    border: 1px solid #cbd5e1;
    border-radius: 10px;
    padding: 10px 12px;
    color: #0f172a;
}
.eloo-kpi-lbl {
    font-size: 0.72rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.03em;
    color: #475569;
}
.eloo-kpi-val {
    font-size: 1.25rem;
    font-weight: 800;
    color: #0f172a;
    margin-top: 2px;
    font-variant-numeric: tabular-nums;
}
.eloo-kpi-sub {
    font-size: 0.74rem;
    color: #64748b;
    margin-top: 1px;
}
.eloo-site-card {
    background: #ffffff;
    border: 1.2px solid #cbd5e1;
    border-radius: 12px;
    overflow: hidden;
    margin-bottom: 0.35rem;
    box-shadow: 0 3px 12px rgba(15, 23, 42, 0.06);
    color: #0f172a;
}
.eloo-site-hdr {
    background: #0f172a;
    color: #f8fafc;
    padding: 11px 14px;
    display: flex;
    flex-wrap: wrap;
    justify-content: space-between;
    align-items: center;
    gap: 8px;
}
.eloo-site-hdr-title {
    font-size: 1.02rem;
    font-weight: 800;
    line-height: 1.25;
}
.eloo-site-hdr-sub {
    font-size: 0.79rem;
    color: #cbd5e1;
    margin-top: 2px;
}
.eloo-gmaps-btn {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    min-height: 36px;
    padding: 6px 12px;
    border-radius: 8px;
    background: #0284c7;
    color: #ffffff !important;
    text-decoration: none !important;
    font-size: 0.8rem;
    font-weight: 700;
    white-space: nowrap;
}
.eloo-gmaps-btn:hover { background: #0369a1; }
.eloo-meta-grid {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 10px 18px;
    background: #f8fafc;
    border-bottom: 1px solid #cbd5e1;
    padding: 10px 14px;
    font-size: 0.83rem;
    line-height: 1.45;
    color: #0f172a;
}
.eloo-meta-col {
    display: flex;
    flex-direction: column;
    gap: 3px;
}
.eloo-meta-col strong { color: #0f172a; }
.eloo-pill {
    display: inline-block;
    padding: 1px 8px;
    border-radius: 999px;
    font-size: 0.72rem;
    font-weight: 700;
    vertical-align: middle;
    margin-left: 4px;
}
.eloo-pill-red { background: #fef2f2; color: #b91c1c; border: 1px solid #fecaca; }
.eloo-pill-green { background: #f0fdf4; color: #15803d; border: 1px solid #bbf7d0; }
.eloo-pill-slate { background: #e2e8f0; color: #334155; border: 1px solid #cbd5e1; }
.eloo-year-strip-wrap {
    padding: 12px 14px 10px 14px;
    background: #ffffff;
}
.eloo-year-strip {
    display: grid;
    grid-auto-flow: column;
    grid-auto-columns: minmax(175px, 1fr);
    gap: 10px;
    overflow-x: auto;
    -webkit-overflow-scrolling: touch;
    scroll-snap-type: x proximity;
    padding-bottom: 4px;
}
.eloo-yr-col {
    display: flex;
    flex-direction: column;
    gap: 6px;
    scroll-snap-align: start;
}
.eloo-img-box {
    border-radius: 7px;
    overflow: hidden;
    border: 1.5px solid #94a3b8;
    background: #f1f5f9;
}
.eloo-img-box.hot { border-color: #b91c1c; }
.eloo-img-cap {
    padding: 4px 6px;
    font-size: 0.73rem;
    font-weight: 700;
    text-align: center;
    line-height: 1.25;
    background: #f8fafc;
    border-bottom: 1px solid #e2e8f0;
    color: #334155;
}
.eloo-img-cap.hot { color: #b91c1c; background: #fef2f2; border-bottom-color: #fecaca; }
.eloo-img-cap.cool { color: #15803d; background: #f0fdf4; border-bottom-color: #bbf7d0; }
.eloo-img-box img {
    width: 100%;
    aspect-ratio: 1 / 1;
    object-fit: cover;
    display: block;
}
.eloo-cam-divider {
    text-align: center;
    font-size: 0.72rem;
    font-weight: 800;
    color: #0f766e;
    border-top: 1px solid #0f766e;
    border-bottom: 1px solid #0f766e;
    padding: 2px 4px;
    background: #f0fdf4;
    border-radius: 3px;
    white-space: nowrap;
}
.eloo-img-foot {
    padding: 4px 6px;
    font-size: 0.72rem;
    font-weight: 700;
    text-align: center;
    color: #334155;
    background: #f8fafc;
    border-top: 1px solid #e2e8f0;
    font-variant-numeric: tabular-nums;
    line-height: 1.25;
}
.eloo-img-legal {
    font-size: 0.65rem;
    font-weight: 600;
    color: #64748b;
    margin-top: 2px;
}
.eloo-strip-legal {
    font-size: 0.73rem;
    font-weight: 600;
    color: #475569;
    background: #f8fafc;
    border: 1px solid #e2e8f0;
    border-radius: 6px;
    padding: 4px 9px;
    margin-bottom: 8px;
    text-align: center;
}
.eloo-terms-box {
    max-width: 720px;
    margin: 1.2rem auto 1rem auto;
    padding: 1.25rem 1.4rem;
    background: #f8fafc;
    border: 1px solid #cbd5e1;
    border-left: 4px solid #b91c1c;
    border-radius: 12px;
    color: #0f172a;
    box-shadow: 0 4px 16px rgba(15, 23, 42, 0.06);
}
.eloo-terms-box h2 {
    margin: 0 0 0.5rem 0;
    font-size: 1.2rem;
    color: #0f172a;
}
.eloo-terms-box p {
    margin: 0;
    font-size: 0.9rem;
    line-height: 1.48;
    color: #334155;
}
.eloo-swipe-hint {
    display: none;
    font-size: 0.72rem;
    color: #64748b;
    text-align: center;
    margin-top: 4px;
}
.eloo-top-link {
    display: inline-block;
    padding: 7px 14px;
    border-radius: 8px;
    border: 1px solid #cbd5e1;
    background: #f8fafc;
    color: #0f172a !important;
    text-decoration: none !important;
    font-size: 0.82rem;
    font-weight: 700;
}
.stButton > button {
    min-height: 42px;
    border-radius: 8px;
    font-weight: 700;
}
@media (max-width: 780px) {
    .eloo-kpi-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    .eloo-meta-grid { grid-template-columns: 1fr; gap: 6px; }
    .eloo-year-strip { grid-auto-columns: minmax(215px, 78vw); }
    .eloo-swipe-hint { display: block; }
    .eloo-site-hdr-title { font-size: 0.94rem; }
    .eloo-gmaps-btn { width: 100%; }
}
</style>""",
        unsafe_allow_html=True,
    )


# ==============================================================================
# 3. CROATIAN FORMATTING & DATA NORMALIZATION HELPERS
# ==============================================================================
def _year_sort_key(yr_val) -> tuple:
    """Extracts the first 4-digit year so epochs sort chronologically."""
    s = str(yr_val).strip()
    m = re.search(r"(\d{4})", s)
    return (int(m.group(1)), s) if m else (9999, s)


def _norm_id_str(val) -> str:
    """Normalizes cluster IDs (e.g., `7138.0` -> `'7138'`)."""
    s = str(val).strip()
    return s[:-2] if s.endswith(".0") else s


def _safe_float(val, default: float = 0.0) -> float:
    """Converts a value to float safely, returning `default` for None/NaN/errors."""
    try:
        if pd.isna(val):
            return default
        num = float(val)
        return default if math.isnan(num) else num
    except Exception:
        return default


def _fmt_hr_int(val) -> str:
    """Formats integers with Croatian dot thousands separators (`4.003`)."""
    try:
        if pd.isna(val):
            return "0"
        return f"{int(round(float(val))):,}".replace(",", ".")
    except Exception:
        return "0"


def _fmt_hr_float(val, decimals: int = 1) -> str:
    """Formats floats in Croatian style (`1.234,5`)."""
    try:
        if pd.isna(val):
            return "0"
        num = float(val)
        if math.isnan(num):
            return "0"
        return f"{num:,.{decimals}f}".replace(",", "\x01").replace(".", ",").replace("\x01", ".")
    except Exception:
        return "0"


def _fmt_hr_pct(val, decimals: int = 1) -> str:
    """Formats percentages in Croatian style (`57,3 %`) with a non-breaking space."""
    try:
        if pd.isna(val):
            return "—"
        num = float(val)
        if math.isnan(num):
            return "—"
        if decimals <= 0:
            return f"{int(round(num))}\u00a0%"
        return f"{num:.{decimals}f}".replace(".", ",") + "\u00a0%"
    except Exception:
        return "—"


def _fmt_hr_year(yr_val) -> str:
    """Formats DGU DOF50 labels (`2017_2018`, `2022`) into Croatian style (`2017./2018.`, `2022.`)."""
    s = str(yr_val).strip().replace("_", "/")
    parts = [p.strip() for p in s.split("/") if p.strip()]
    return "/".join(f"{p}." if p.isdigit() else p for p in parts) if parts else s


def _fmt_hr_year_list(raw_list) -> str:
    """Formats comma-separated survey epoch strings into Croatian style."""
    if raw_list is None or (isinstance(raw_list, float) and math.isnan(raw_list)):
        return "—"
    return ", ".join(_fmt_hr_year(t.strip()) for t in str(raw_list).split(",") if t.strip())


def _normalize_county_label(raw_name, iso_code: str = "") -> str:
    """Resolves official Croatian county names via ISO 3166-2:HR or English fallback."""
    iso_clean = str(iso_code or "").strip().upper()
    if iso_clean and iso_clean != "NONE" and iso_clean in HR_COUNTY_ISO_TO_HR:
        return HR_COUNTY_ISO_TO_HR[iso_clean]
    if raw_name is None or (isinstance(raw_name, float) and math.isnan(raw_name)):
        return "Republika Hrvatska"
    clean = re.sub(r"\s+", " ", str(raw_name)).strip()
    if not clean:
        return "Republika Hrvatska"
    low_key = clean.lower()
    stripped_key = re.sub(r"\s+county$", "", low_key).strip()
    return HR_COUNTY_EN_TO_HR.get(low_key, HR_COUNTY_EN_TO_HR.get(stripped_key, clean))


def _to_bool_series(series: pd.Series) -> pd.Series:
    """Safely coerces boolean, numeric, or string Series to strict bool."""
    if pd.api.types.is_bool_dtype(series):
        return series.fillna(False).astype(bool)
    if pd.api.types.is_numeric_dtype(series):
        return series.fillna(0).astype(float) != 0.0
    return series.fillna("").astype(str).str.strip().str.lower().isin({"true", "1", "yes", "da"})


def _find_first_existing(candidates: tuple):
    """Returns the first matching file path across `DATA_SEARCH_DIRS`, or None."""
    for d in DATA_SEARCH_DIRS:
        for fname in candidates:
            fp = d / fname
            if fp.exists():
                return fp
    return None


# ==============================================================================
# 4. CACHED DATA LOADER & SIMPLIFIED B&W OSM GEOJSON LOADER (D3-GEO CW WINDING)
# ==============================================================================
@st.cache_data(show_spinner="Učitavanje podataka...")
def load_datasets() -> tuple:
    """Loads Master and Timeline tables (prefers compact Parquet, falls back to CSV)."""
    m_fp = _find_first_existing(MASTER_FILES)
    t_fp = _find_first_existing(TIMELINE_FILES)
    if m_fp is None or t_fp is None:
        return pd.DataFrame(), pd.DataFrame(), "Nije pronađena datoteka"

    if m_fp.suffix.lower() == ".parquet":
        df_m = pd.read_parquet(m_fp)
    else:
        df_m = pd.read_csv(
            m_fp,
            encoding="utf-8-sig",
            dtype={"cluster_id": str, "corine_code": str, "first_year": str, "latest_year": str, "prev_year": str},
            low_memory=False,
        )

    if t_fp.suffix.lower() == ".parquet":
        df_t = pd.read_parquet(t_fp)
    else:
        df_t = pd.read_csv(
            t_fp,
            encoding="utf-8-sig",
            dtype={"cluster_id": str, "corine_code": str, "image_year": str, "prev_year": str},
            low_memory=False,
        )

    # Consistent string normalization for joins, map matching, and dropdowns
    for d in (df_m, df_t):
        d["_cid_str"] = d["cluster_id"].apply(_norm_id_str)
        if "corine_code" in d.columns:
            d["corine_code"] = (
                d["corine_code"]
                .fillna("0")
                .astype(str)
                .str.strip()
                .str.replace(r"\.0$", "", regex=True)
                .replace({"": "0", "nan": "0", "None": "0", "<NULL>": "0"})
            )
        else:
            d["corine_code"] = "0"

        if "county_hr" in d.columns:
            d["county_hr"] = d["county_hr"].apply(lambda v: _normalize_county_label(v))
        else:
            d["county_hr"] = "Republika Hrvatska"

        if "municipality_hr" in d.columns:
            d["municipality_hr"] = d["municipality_hr"].fillna("Nepoznata JLS").astype(str).str.strip()
        else:
            d["municipality_hr"] = "Nepoznata JLS"

        if "corine_name_hr" not in d.columns:
            d["corine_name_hr"] = d["corine_code"].map(lambda c: f"CORINE klasa {c}")

    # Master numeric & boolean hygiene
    if "is_actionable_latest" in df_m.columns:
        df_m["is_actionable_latest"] = _to_bool_series(df_m["is_actionable_latest"])
    else:
        df_m["is_actionable_latest"] = False

    df_m["latest_certainty_pct"] = pd.to_numeric(df_m.get("latest_certainty_pct", 0.0), errors="coerce").fillna(0.0)
    df_m["latest_area_m2"] = pd.to_numeric(df_m.get("latest_area_m2", 0.0), errors="coerce").fillna(0.0)
    df_m["corine_threshold_pct"] = pd.to_numeric(df_m.get("corine_threshold_pct", 50.0), errors="coerce").fillna(50.0)
    if "peak_area_m2" in df_m.columns:
        df_m["peak_area_m2"] = pd.to_numeric(df_m["peak_area_m2"], errors="coerce").fillna(df_m["latest_area_m2"])
    if "latest_pile_count" in df_m.columns:
        df_m["latest_pile_count"] = pd.to_numeric(df_m["latest_pile_count"], errors="coerce").fillna(0).astype(int)
    if "has_area_decreased" in df_m.columns:
        df_m["has_area_decreased"] = _to_bool_series(df_m["has_area_decreased"])
    for opt_num_col in ("prev_area_m2", "area_change_vs_prev_m2", "area_change_vs_prev_pct"):
        if opt_num_col in df_m.columns:
            df_m[opt_num_col] = pd.to_numeric(df_m[opt_num_col], errors="coerce")

    # Timeline numeric & boolean hygiene
    if "is_waste_detected" in df_t.columns:
        df_t["is_waste_detected"] = _to_bool_series(df_t["is_waste_detected"])
    else:
        df_t["is_waste_detected"] = False
    for tl_num_col in (
        "composite_certainty_pct",
        "estimated_area_m2",
        "aw_out1_global_waste_prob",
        "skyclip_out1_global_waste_prob",
        "aw_out3_cam_global_max",
    ):
        if tl_num_col in df_t.columns:
            df_t[tl_num_col] = pd.to_numeric(df_t[tl_num_col], errors="coerce").fillna(0.0)
    if "aw_out11_area_m2_elbow" in df_t.columns:
        df_t["aw_out11_area_m2_elbow"] = pd.to_numeric(df_t["aw_out11_area_m2_elbow"], errors="coerce")

    source_info = f"{m_fp.name} ({_fmt_hr_int(len(df_m))} lokacija)"
    return df_m, df_t, source_info


def _ring_signed_area(ring: list) -> float:
    """Computes twice the signed shoelace area of a lon/lat ring (>0 = CCW, <0 = CW)."""
    if len(ring) < 3:
        return 0.0
    total = 0.0
    for i in range(len(ring) - 1):
        x1, y1 = ring[i][0], ring[i][1]
        x2, y2 = ring[i + 1][0], ring[i + 1][1]
        total += (x1 * y2) - (x2 * y1)
    return total


def _ensure_d3_cw_winding(geom: dict) -> dict:
    """
    Guarantees **d3-geo spherical winding** required by Plotly `go.Choropleth`
    (opposite of RFC 7946):
      - Exterior rings: CLOCKWISE (negative shoelace area in lon/lat)
      - Interior hole rings: COUNTER-CLOCKWISE (positive shoelace area)
    Prevents missing polygons (e.g., Zadarska županija) and full-canvas black fills.
    """
    def _fix_poly(rings: list) -> list:
        if not rings:
            return []
        out = []
        for idx, r in enumerate(rings):
            if len(r) < 4:
                continue
            pts = [[round(float(p[0]), 4), round(float(p[1]), 4)] for p in r]
            if pts[0] != pts[-1]:
                pts.append(pts[0])
            area2 = _ring_signed_area(pts)
            # Drop degenerate zero-area slivers; never promote a hole if exterior dropped
            if abs(area2) < 1e-10:
                if idx == 0:
                    return []
                continue
            if idx == 0 and area2 > 0.0:
                pts.reverse()
            elif idx > 0 and area2 < 0.0:
                pts.reverse()
            out.append(pts)
        return out

    g_type = geom.get("type")
    coords = geom.get("coordinates", [])
    if g_type == "Polygon":
        return {"type": "Polygon", "coordinates": _fix_poly(coords)}
    if g_type == "MultiPolygon":
        return {"type": "MultiPolygon", "coordinates": [fp for p in coords if (fp := _fix_poly(p))]}
    return geom


@st.cache_data(ttl=86400, show_spinner=False)
def load_croatia_adm1_geojson():
    """
    Loads local simplified `hrv_adm1_simplified.geojson` (~60–220 KB) and
    rewinds rings to d3-geo clockwise exterior winding in memory so even older
    RFC 7946 GeoJSON exports render accurately inside Plotly `go.Choropleth`.
    """
    def _normalize_features(raw_features: list) -> list:
        valid_features = []
        for feat in raw_features:
            props = dict(feat.get("properties") or {})
            iso_code = str(props.get("shapeISO") or props.get("ISO_3166_2") or "").strip().upper()
            raw_county = props.get("county_hr") or props.get("shapeName") or props.get("name") or ""
            county_hr = _normalize_county_label(raw_county, iso_code=iso_code)
            geom = feat.get("geometry")
            if not geom or not county_hr or county_hr == "Republika Hrvatska":
                continue
            fixed_geom = _ensure_d3_cw_winding(geom)
            if fixed_geom.get("coordinates"):
                valid_features.append({
                    "type": "Feature",
                    "id": county_hr,
                    "properties": {"county_hr": county_hr, "shapeISO": iso_code},
                    "geometry": fixed_geom,
                })
        return valid_features

    local_fp = _find_first_existing((GEOJSON_FILE,))
    if local_fp is not None:
        try:
            gj = json.loads(local_fp.read_text(encoding="utf-8"))
            valid_features = _normalize_features(gj.get("features", []))
            if valid_features:
                return {"type": "FeatureCollection", "features": valid_features}
        except Exception:
            pass

    # Fallback: fetch simplified geometry once from geoBoundaries Open API
    try:
        headers = {"User-Agent": "ELOO-Croatia-Streamlit-App/1.0 (+https://www.geoboundaries.org/)"}
        api_url = "https://www.geoboundaries.org/api/current/gbOpen/HRV/ADM1/"
        with urllib.request.urlopen(urllib.request.Request(api_url, headers=headers), timeout=30) as resp:
            meta = json.loads(resp.read().decode("utf-8"))
        dl_url = meta.get("simplifiedGeometryGeoJSON") or meta.get("gjDownloadURL")
        if not dl_url:
            return None
        with urllib.request.urlopen(urllib.request.Request(dl_url, headers=headers), timeout=45) as resp:
            raw_gj = json.loads(resp.read().decode("utf-8"))

        valid_features = _normalize_features(raw_gj.get("features", []))
        if not valid_features:
            return None

        slim_gj = {"type": "FeatureCollection", "features": valid_features}
        save_dir = Path("./github_export")
        if save_dir.exists():
            try:
                (save_dir / GEOJSON_FILE).write_text(
                    json.dumps(slim_gj, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
                )
            except OSError:
                pass
        return slim_gj
    except Exception:
        return None


# ==============================================================================
# 5. LIGHTWEIGHT B&W VECTOR MAP OF CROATIA (PLOTLY CHOROPLETH, ZERO TILES)
# ==============================================================================
def build_bw_county_map(
    geojson: dict,
    county_counts: dict,
    selected_county: str,
) -> go.Figure:
    """
    Renders a single-trace minimalist black-and-white clickable vector map of
    all 21 Croatian county polygons (OSM-derived geoBoundaries `ADM1`, including
    Grad Zagreb as its real polygon — no placeholder dot and no map tiles).
    Uses a hard colorstep at 0.99 so ONLY the selected county turns dark while
    unselected polygons stay crisp light grayscale without dimming.
    """
    all_counties = [f["properties"]["county_hr"] for f in geojson.get("features", [])]
    max_cnt = max((int(county_counts.get(c, 0)) for c in all_counties), default=0)
    denom = max(max_cnt, 1)

    z_vals = []
    hover_texts = []
    for c in all_counties:
        cnt = int(county_counts.get(c, 0))
        if c == selected_county:
            z_vals.append(1.0)
            hint = "Kliknite za poništavanje"
        elif cnt <= 0:
            z_vals.append(0.0)
            hint = "Kliknite za odabir"
        else:
            # Map non-zero counts into [0.08, 0.60] grayscale band, leaving [0.99, 1.00] for selection
            z_vals.append(0.08 + 0.52 * (cnt / denom))
            hint = "Kliknite za odabir"
        hover_texts.append(
            f"<b>{c}</b><br>Lokacija: {_fmt_hr_int(cnt)}<br><i>{hint}</i>"
        )

    fig = go.Figure(
        data=[
            go.Choropleth(
                geojson=geojson,
                locations=all_counties,
                featureidkey="properties.county_hr",
                z=z_vals,
                zmin=0.0,
                zmax=1.0,
                colorscale=[
                    [0.00, "#ffffff"],
                    [0.05, "#f8fafc"],
                    [0.08, "#e2e8f0"],
                    [0.60, "#94a3b8"],
                    [0.98, "#94a3b8"],
                    [0.99, SELECTED_COUNTY_COLOR],
                    [1.00, SELECTED_COUNTY_COLOR],
                ],
                showscale=False,
                marker=dict(
                    line=dict(color="#111827", width=1.0),
                    opacity=1.0,
                ),
                selected=dict(marker=dict(opacity=1.0)),
                unselected=dict(marker=dict(opacity=1.0)),
                hovertext=hover_texts,
                hoverinfo="text",
                hoverlabel=dict(bgcolor="#0f172a", font_color="#ffffff", bordercolor="#0f172a"),
                customdata=all_counties,
            )
        ]
    )

    fig.update_geos(
        fitbounds="locations",
        visible=False,
        showframe=False,
        showland=False,
        showocean=False,
        showcoastlines=False,
        showcountries=False,
        bgcolor="#ffffff",
        projection_type="mercator",
    )
    fig.update_layout(
        margin=dict(l=2, r=2, t=2, b=2),
        height=260,
        paper_bgcolor="#ffffff",
        plot_bgcolor="#ffffff",
        dragmode=False,
        clickmode="event+select",
        showlegend=False,
    )
    return fig


# ==============================================================================
# 6. LAZY IMAGE FETCHING & PURE-NUMPY `jet` CAM COMPOSITING (NO MATPLOTLIB)
# ==============================================================================
def _numpy_jet_rgb(vals: np.ndarray) -> np.ndarray:
    """Pure-NumPy standard `jet` colormap matching Matplotlib without importing Matplotlib."""
    v = np.clip(vals, 0.0, 1.0)
    r = np.clip(1.5 - np.abs(4.0 * v - 3.0), 0.0, 1.0)
    g = np.clip(1.5 - np.abs(4.0 * v - 2.0), 0.0, 1.0)
    b = np.clip(1.5 - np.abs(4.0 * v - 1.0), 0.0, 1.0)
    return np.stack([r, g, b], axis=-1).astype(np.float32)


def _composite_rgb_with_cam(rgb_arr: np.ndarray, cam_arr: np.ndarray) -> np.ndarray:
    """
    Mirrors `_composite_rgb_with_cam` in `build_eloo_github_dataset.py` exactly,
    including adaptive sub-threshold scaling for faint activations.
    """
    rgb_f = np.asarray(rgb_arr, dtype=np.float32) / 255.0
    cam = np.clip(np.asarray(cam_arr, dtype=np.float32), 0.0, 1.0)
    cam_peak = float(np.max(cam)) if cam.size > 0 else 0.0

    if cam_peak > 0.005:
        if cam_peak >= 0.18:
            mask = cam >= 0.18
            cam_norm = cam
            alpha_val = 0.54
        else:
            noise_floor = 0.35 * cam_peak
            mask = cam > noise_floor
            vmax = max(cam_peak, 0.22)
            cam_norm = np.clip(cam / vmax, 0.0, 1.0)
            alpha_val = 0.48

        if np.any(mask):
            jet_rgb = _numpy_jet_rgb(cam_norm)
            rgb_f[mask] = (1.0 - alpha_val) * rgb_f[mask] + alpha_val * jet_rgb[mask]

    return np.clip(np.round(rgb_f * 255.0), 0, 255).astype(np.uint8)


def _pil_to_jpeg_data_uri(arr: np.ndarray, quality: int = JPEG_QUALITY) -> str:
    """Encodes a small uint8 RGB thumbnail as an inline JPEG data URI for fast paired HTML rendering."""
    buf = io.BytesIO()
    Image.fromarray(arr, mode="RGB").save(buf, format="JPEG", quality=quality, optimize=True)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/jpeg;base64,{b64}"


def _placeholder_data_uri(label: str = "Snimka nedostupna") -> str:
    """Generates a tiny neutral SVG placeholder data URI if a remote asset fails to load."""
    safe = html.escape(label)
    svg = (
        f"<svg xmlns='http://www.w3.org/2000/svg' width='280' height='280' viewBox='0 0 280 280'>"
        f"<rect width='280' height='280' fill='#e2e8f0'/>"
        f"<text x='140' y='144' text-anchor='middle' font-family='sans-serif' font-size='14' fill='#475569'>{safe}</text>"
        f"</svg>"
    )
    return "data:image/svg+xml;charset=utf-8," + urllib.parse.quote(svg)


def _safe_url_path(rel_path: str) -> str:
    return "/".join(urllib.parse.quote(seg) for seg in str(rel_path).lstrip("/").split("/"))


@st.cache_data(ttl=3600, max_entries=120, show_spinner=False)
def fetch_year_thumbnail_pair(source_chunk: str, file_name: str, rel_aw_overlay_path: str) -> tuple:
    """
    Lazily fetches ONE epoch's orthophoto + AerialWaste CAM PNG from Hugging Face,
    resizes both to `THUMB_PX × THUMB_PX`, and returns `(raw_data_uri, cam_data_uri)`.
    Bounded `max_entries=120` keeps RAM strictly flat on free Streamlit Cloud.
    """
    rgb_arr = None
    if source_chunk and file_name:
        rgb_url = (
            f"https://huggingface.co/datasets/{SOURCE_IMAGES_REPO_ID}/resolve/main/data/"
            f"{_safe_url_path(source_chunk)}/{urllib.parse.quote(str(file_name))}"
        )
        try:
            r = requests.get(rgb_url, timeout=HTTP_TIMEOUT_SEC)
            if r.status_code == 200 and r.content:
                with Image.open(io.BytesIO(r.content)) as im:
                    rgb_arr = np.asarray(
                        im.convert("RGB").resize((THUMB_PX, THUMB_PX), Image.BILINEAR),
                        dtype=np.uint8,
                    )
        except Exception:
            rgb_arr = None

    if rgb_arr is None:
        ph = _placeholder_data_uri("Nedostupna snimka")
        return ph, ph

    cam_arr = np.zeros((THUMB_PX, THUMB_PX), dtype=np.float32)
    if rel_aw_overlay_path and str(rel_aw_overlay_path).lower() not in ("nan", "none", ""):
        cam_url = (
            f"https://huggingface.co/datasets/{SCANS_REPO_ID}/resolve/main/"
            f"{REMOTE_PREFIX}/{_safe_url_path(rel_aw_overlay_path)}"
        )
        try:
            r_cam = requests.get(cam_url, timeout=HTTP_TIMEOUT_SEC)
            if r_cam.status_code == 200 and r_cam.content:
                with Image.open(io.BytesIO(r_cam.content)) as im:
                    cam_arr = (
                        np.asarray(
                            im.convert("L").resize((THUMB_PX, THUMB_PX), Image.BILINEAR),
                            dtype=np.float32,
                        )
                        / 255.0
                    )
        except Exception:
            pass

    raw_uri = _pil_to_jpeg_data_uri(rgb_arr)
    comp_arr = _composite_rgb_with_cam(rgb_arr, cam_arr)
    cam_uri = _pil_to_jpeg_data_uri(comp_arr)
    return raw_uri, cam_uri


# ==============================================================================
# 7. PDF-STYLE SITE CARD RENDERER (PAIRED RGB + CAM ON BOTH PC & PHONE)
# ==============================================================================
def _build_trend_badge_html(site_row: pd.Series) -> str:
    """Formats the longitudinal dump-size change pill badge when data exists."""
    trend_code = str(site_row.get("area_trend_code", "") or "").strip()
    pct_val = site_row.get("area_change_vs_prev_pct")
    has_pct = pct_val is not None and not pd.isna(pct_val)

    if trend_code == "REMEDIATED_ZERO":
        return '<span class="eloo-pill eloo-pill-green">0 m² (-100\u00a0%)</span>'
    if trend_code == "SHRUNK_SIGNIFICANT":
        lbl = _fmt_hr_pct(pct_val, 0) if has_pct else "Smanjeno"
        return f'<span class="eloo-pill eloo-pill-green">{html.escape(lbl)}</span>'
    if trend_code == "EXPANDED_OR_NEW":
        if has_pct:
            sign = "+" if float(pct_val) > 0 else ""
            return f'<span class="eloo-pill eloo-pill-red">{html.escape(sign + _fmt_hr_pct(pct_val, 0))}</span>'
        return ""
    if trend_code == "STABLE_SIZE" and has_pct:
        sign = "+" if float(pct_val) > 0 else ""
        return f'<span class="eloo-pill eloo-pill-slate">{html.escape(sign + _fmt_hr_pct(pct_val, 0))}</span>'
    return ""


def render_site_card(site_row: pd.Series, tl_df: pd.DataFrame):
    """Renders one complete, touch-friendly PDF-style site card with all survey epochs."""
    cid = html.escape(_norm_id_str(site_row["cluster_id"]))
    county_hr = html.escape(str(site_row.get("county_hr", "Republika Hrvatska")))
    muni_hr = html.escape(str(site_row.get("municipality_hr", "Nepoznata JLS")))
    corine_code = html.escape(str(site_row.get("corine_code", "0")))
    corine_name = html.escape(str(site_row.get("corine_name_hr", "")))
    traj_hr = html.escape(str(site_row.get("trajectory_hr", "—")))
    years_disp = html.escape(_fmt_hr_year_list(site_row.get("years_observed_list", "")))
    years_cnt_raw = site_row.get("years_observed_count")
    years_cnt = int(years_cnt_raw) if (years_cnt_raw is not None and pd.notna(years_cnt_raw)) else len(tl_df)
    latest_yr_disp = html.escape(_fmt_hr_year(site_row.get("latest_year", "")))

    cert_pct = _safe_float(site_row.get("latest_certainty_pct"), 0.0)
    thresh_pct = _safe_float(site_row.get("corine_threshold_pct"), 50.0)
    area_m2 = _safe_float(site_row.get("latest_area_m2"), 0.0)
    piles = int(_safe_float(site_row.get("latest_pile_count"), 0.0))
    is_act = bool(site_row.get("is_actionable_latest", False))
    raw_ctx = site_row.get("latest_skyclip_context_hr")
    sky_ctx_txt = (
        str(raw_ctx).strip()
        if (raw_ctx is not None and pd.notna(raw_ctx) and str(raw_ctx).strip())
        else "Uočeni elementi u okolišu: mješovito okruženje."
    )
    sky_ctx = html.escape(sky_ctx_txt)

    lat_v = site_row.get("centroid_lat")
    lon_v = site_row.get("centroid_lon")
    coords_str = (
        f"{float(lat_v):.5f}° N, {float(lon_v):.5f}° E"
        if (lat_v is not None and lon_v is not None and pd.notna(lat_v) and pd.notna(lon_v))
        else "N/A"
    )
    gmaps_url = str(site_row.get("google_maps_satellite_url", "") or "").strip()
    gmaps_html = (
        f'<a class="eloo-gmaps-btn" href="{html.escape(gmaps_url, quote=True)}" target="_blank" rel="noopener noreferrer">'
        f'Google Karte (Satelit) ↗</a>'
        if gmaps_url.startswith(("https://", "http://"))
        else ""
    )

    status_pill = (
        f'<span class="eloo-pill eloo-pill-red">{html.escape(LABELS["above_thresh"])}</span>'
        if is_act
        else f'<span class="eloo-pill eloo-pill-green">{html.escape(LABELS["below_thresh"])}</span>'
    )
    area_line_html = (
        f'{_fmt_hr_int(area_m2)} m² ({html.escape(LABELS["hotspots_label"])}: {piles})'
        if is_act or area_m2 > 0.0
        else "0 m² (ispod praga)"
    )
    trend_badge_html = _build_trend_badge_html(site_row)

    # Sort all available survey years chronologically and fetch paired RGB + CAM thumbnails
    if not tl_df.empty and "image_year" in tl_df.columns:
        tl_sorted = tl_df.copy()
        tl_sorted["_yr_key"] = tl_sorted["image_year"].apply(_year_sort_key)
        tl_sorted = tl_sorted.sort_values("_yr_key", ascending=True).reset_index(drop=True)
    else:
        tl_sorted = pd.DataFrame()

    year_cols_html = []
    for _, yr_row in tl_sorted.iterrows():
        yr_lbl = html.escape(_fmt_hr_year(yr_row.get("image_year", "")))
        yr_cert = _safe_float(yr_row.get("composite_certainty_pct"), 0.0)
        yr_area = _safe_float(yr_row.get("estimated_area_m2"), 0.0)
        yr_det = bool(yr_row.get("is_waste_detected", False))

        src_chunk = "" if pd.isna(yr_row.get("source_chunk")) else str(yr_row.get("source_chunk", "")).strip()
        f_name = "" if pd.isna(yr_row.get("file_name")) else str(yr_row.get("file_name", "")).strip()
        aw_rel = "" if pd.isna(yr_row.get("rel_aw_overlay_path")) else str(yr_row.get("rel_aw_overlay_path", "")).strip()
        raw_uri, cam_uri = fetch_year_thumbnail_pair(src_chunk, f_name, aw_rel)

        cls_box = "hot" if yr_det else ""
        cls_cap = "hot" if yr_det else "cool"
        cap_status = (
            f"{html.escape(LABELS['above_thresh'])} ({_fmt_hr_pct(yr_cert, 0)})"
            if yr_det
            else f"{html.escape(LABELS['below_thresh'])} ({_fmt_hr_pct(yr_cert, 0)})"
        )
        foot_lbl = (
            f"Aktivirana površina: {_fmt_hr_int(yr_area)} m²"
            if yr_det
            else f"Karta fokusa ({yr_lbl})"
        )

        year_cols_html.append(
            f'<div class="eloo-yr-col">'
            f'<div class="eloo-img-box {cls_box}">'
            f'<div class="eloo-img-cap {cls_cap}">Snimka {yr_lbl}<br>{cap_status}</div>'
            f'<img src="{raw_uri}" alt="Ortofoto {yr_lbl}" loading="lazy"/>'
            f'</div>'
            f'<div class="eloo-cam-divider">{html.escape(LABELS["divider_cam"])}</div>'
            f'<div class="eloo-img-box {cls_box}">'
            f'<img src="{cam_uri}" alt="CAM {yr_lbl}" loading="lazy"/>'
            f'<div class="eloo-img-foot">'
            f'<div>{html.escape(foot_lbl)}</div>'
            f'<div class="eloo-img-legal">{html.escape(LABELS["legal_note"])}</div>'
            f'</div>'
            f'</div>'
            f'</div>'
        )

    strip_inner = "".join(year_cols_html) if year_cols_html else "<p style='padding:10px;'>Nema dostupnih snimaka.</p>"

    card_html = (
        f'<div class="eloo-site-card">'
        f'<div class="eloo-site-hdr">'
        f'<div>'
        f'<div class="eloo-site-hdr-title">ID {cid} — {muni_hr} ({county_hr}) {status_pill}</div>'
        f'<div class="eloo-site-hdr-sub">Koordinate: {html.escape(coords_str)}</div>'
        f'</div>'
        f'{gmaps_html}'
        f'</div>'
        f'<div class="eloo-meta-grid">'
        f'<div class="eloo-meta-col">'
        f'<div>• <strong>Pokrov zemljišta (CORINE):</strong> CLC {corine_code} – {corine_name}</div>'
        f'<div>• <strong>Višegodišnji status:</strong> {traj_hr}</div>'
        f'<div>• <strong>Godine snimanja ({years_cnt}):</strong> {years_disp}</div>'
        f'</div>'
        f'<div class="eloo-meta-col">'
        f'<div>• <strong>{html.escape(LABELS["certainty"])} ({latest_yr_disp}):</strong> '
        f'{_fmt_hr_pct(cert_pct, 1)} (prag CORINE: {_fmt_hr_pct(thresh_pct, 1)})</div>'
        f'<div>• <strong>{html.escape(LABELS["area_label"])}:</strong> '
        f'{area_line_html} {trend_badge_html}</div>'
        f'<div>• <strong>{html.escape(LABELS["context_label"])}:</strong> {sky_ctx}</div>'
        f'</div>'
        f'</div>'
        f'<div class="eloo-year-strip-wrap">'
        f'<div class="eloo-strip-legal">Izvor snimaka: DGU DOF50 (Državna geodetska uprava) • '
        f'<strong>{html.escape(LABELS["legal_note"])}</strong></div>'
        f'<div class="eloo-year-strip">{strip_inner}</div>'
        f'<div class="eloo-swipe-hint">← Povucite prstom lijevo/desno za ostale godine →</div>'
        f'</div>'
        f'</div>'
    )
    st.markdown(card_html, unsafe_allow_html=True)

    # Collapsed per-site technical expander for analysts (keeps main UI calm)
    with st.expander(f"Tehnički detalji modela — ID {cid}", expanded=False):
        latest_row = tl_sorted.iloc[-1] if not tl_sorted.empty else pd.Series(dtype=object)
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("AerialWaste (zadnja)", _fmt_hr_pct(_safe_float(latest_row.get("aw_out1_global_waste_prob"), 0.0) * 100.0, 1))
        c2.metric("SkyCLIP (zadnja)", _fmt_hr_pct(_safe_float(latest_row.get("skyclip_out1_global_waste_prob"), 0.0) * 100.0, 1))
        c3.metric("CAM maksimum", f"{_safe_float(latest_row.get('aw_out3_cam_global_max'), 0.0):.2f}")
        peak_m2 = _safe_float(site_row.get("peak_area_m2"), area_m2)
        c4.metric("Povijesni maksimum", f"{_fmt_hr_int(peak_m2)} m²")
        details_parts = []
        if "latest_agreement_hr" in site_row and pd.notna(site_row["latest_agreement_hr"]):
            details_parts.append(f"Suglasnost modela: **{site_row['latest_agreement_hr']}**")
        raw_aw_m2 = latest_row.get("aw_out11_area_m2_elbow")
        if raw_aw_m2 is not None and pd.notna(raw_aw_m2):
            details_parts.append(f"Sirova AW površina (prije praga): **{_fmt_hr_int(raw_aw_m2)} m²**")
        if details_parts:
            st.caption(" • ".join(details_parts))


# ==============================================================================
# 8. SESSION STATE & TWO-WAY MAP <-> DROPDOWN SYNCHRONIZATION
# ==============================================================================
def _init_state():
    defaults = {
        "selected_county": "ALL",
        "selected_muni": "ALL",
        "map_reset_ver": 0,
        "page_idx": 0,
        "terms_accepted": False,
        "terms_auto_shown": False,
        "show_terms_manual": False,
    }
    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v


def _terms_dialog_body(is_modal: bool = True):
    """Renders legal attribution, disclaimer, and Stage 2 privacy Terms of Use."""
    st.markdown(
        """Prije korištenja aplikacije molimo pročitajte sljedeće uvjete i napomene:

- **Izvor lokacijskih podataka:** Podaci su javno dostupni iz sustava **ELOO** (*Evidencija lokalno odbačenog otpada*).
- **Izvor zračnih snimaka:** Prikazane ortofoto snimke javno su dostupni podaci koje objavljuje **DGU** (*Državna geodetska uprava*, DGU DOF50, 2017./2018. – 2025./2026.).
- **Dodatni referentni slojevi:** Upravne granice preuzete su iz *OpenStreetMap / geoBoundaries (HRV ADM1)*, a klase pokrova zemljišta iz sloja *CORINE Land Cover*.
- **Pravna napomena:** Sve oznake, ocjene **osjetljivosti skenera** i procjene površine rezultat su automatskog računalnog pregleda. **Procjena nije pravni nalaz** niti utvrđenje prekršaja; aplikacija služi isključivo kao informativna i tehnička potpora pregledu.
- **Privatnost i 2. faza analize:** Radi zaštite privatnosti građana i vlasnika parcela, **2. faza analize neće sadržavati geografske koordinate** lokacija."""
    )
    btn_label = "Zatvori" if st.session_state.get("terms_accepted", False) else "Prihvaćam i otvaram pregled"
    btn_key = "terms_dialog_accept_btn" if is_modal else "terms_inline_accept_btn"
    if st.button(btn_label, type="primary", use_container_width=True, key=btn_key):
        st.session_state["terms_accepted"] = True
        st.session_state["show_terms_manual"] = False
        st.rerun()


# Compatibility wrapper supporting Streamlit >= 1.35 (`experimental_dialog` and `dialog`)
_ST_DIALOG = getattr(st, "dialog", None) or getattr(st, "experimental_dialog", None)
open_terms_dialog = (
    _ST_DIALOG("Uvjeti korištenja i izvori podataka")(_terms_dialog_body)
    if _ST_DIALOG is not None
    else None
)


def _on_county_select_change():
    picked = st.session_state.get("county_selectbox_val", "Sve županije")
    st.session_state["selected_county"] = "ALL" if picked == "Sve županije" else picked
    st.session_state["selected_muni"] = "ALL"
    st.session_state["page_idx"] = 0
    # Bump map key so any stale Plotly selection highlight resets cleanly
    st.session_state["map_reset_ver"] += 1


def _on_muni_select_change():
    picked = st.session_state.get("muni_selectbox_val", "Svi gradovi i općine")
    st.session_state["selected_muni"] = "ALL" if picked == "Svi gradovi i općine" else picked
    st.session_state["page_idx"] = 0


def _reset_filters_page():
    st.session_state["page_idx"] = 0


def _extract_clicked_county(sel_event):
    """Safely extracts `county_hr` from Streamlit Plotly `on_select` return object."""
    if sel_event is None:
        return None
    try:
        selection = getattr(sel_event, "selection", None)
        if selection is None and isinstance(sel_event, dict):
            selection = sel_event.get("selection", {})
        points = getattr(selection, "points", None)
        if points is None and isinstance(selection, dict):
            points = selection.get("points", [])
        if not points:
            return None
        pt = points[0]
        if isinstance(pt, dict):
            loc = pt.get("location")
            if loc:
                return str(loc)
            cd = pt.get("customdata")
            if isinstance(cd, list) and cd:
                return str(cd[0])
            if isinstance(cd, str):
                return cd
    except Exception:
        return None
    return None


# ==============================================================================
# 9. MAIN APP
# ==============================================================================
def main():
    inject_custom_css()
    _init_state()

    # First-visit Terms of Use gate (runs before loading datasets or fetching HF imagery)
    if not st.session_state["terms_accepted"]:
        if open_terms_dialog is not None and not st.session_state["terms_auto_shown"]:
            st.session_state["terms_auto_shown"] = True
            open_terms_dialog()
        st.markdown('<div class="eloo-topbar-accent"></div>', unsafe_allow_html=True)
        st.markdown(
            '<div class="eloo-terms-box">'
            '<h2>Uvjeti korištenja i izvori podataka</h2>'
            '<p>Za prvi pristup pregledu potrebno je potvrditi uvjete korištenja '
            '(javni podaci sustava <strong>ELOO</strong> i snimke <strong>DGU</strong>, '
            'napomena da <strong>procjena nije pravni nalaz</strong> te obavijest o '
            'uklanjanju koordinata u 2. fazi analize radi privatnosti).</p>'
            '</div>',
            unsafe_allow_html=True,
        )
        c_t1, c_t2, _ = st.columns([1.4, 1.4, 2.2])
        with c_t1:
            if st.button("Prihvaćam i otvaram pregled", type="primary", use_container_width=True, key="terms_gate_accept_btn"):
                st.session_state["terms_accepted"] = True
                st.rerun()
        with c_t2:
            if open_terms_dialog is not None and st.button("Pročitaj uvjete korištenja", use_container_width=True, key="terms_gate_reopen_btn"):
                open_terms_dialog()
        if open_terms_dialog is None:
            with st.expander("Uvjeti korištenja i izvori podataka", expanded=True):
                _terms_dialog_body(is_modal=False)
        st.stop()

    # Optional manual re-open from sidebar (clears flag first to prevent re-open loops on close)
    if st.session_state.get("show_terms_manual", False):
        st.session_state["show_terms_manual"] = False
        if open_terms_dialog is not None:
            open_terms_dialog()
        else:
            with st.expander("Uvjeti korištenja i izvori podataka", expanded=True):
                _terms_dialog_body(is_modal=False)

    df_master, df_timeline, source_info = load_datasets()
    if df_master.empty:
        st.error(
            "Podaci nisu pronađeni. Postavite `eloo_clusters_master.csv` / `eloo_clusters_timeline.csv` "
            "(ili `.parquet` datoteke) u mapu `./github_export/`."
        )
        st.stop()

    geojson_adm1 = load_croatia_adm1_geojson()
    geo_counties = (
        [f["properties"]["county_hr"] for f in geojson_adm1.get("features", [])]
        if geojson_adm1 and geojson_adm1.get("features")
        else []
    )

    # ==========================================================================
    # LEFT COLLAPSIBLE FILTER TAB (`st.sidebar`)
    # ==========================================================================
    with st.sidebar:
        st.markdown("### Filtri lokacija")
        focus_mode = st.toggle(
            "Fokus na snimke (sažmi zaglavlje)",
            value=False,
            help="Sakriva gornje sažetke i ostavlja maksimum prostora za snimke. Za skrivanje cijelog izbornika kliknite strelicu « na vrhu.",
        )

        # --- Primary Filter 1: PDF threshold toggle & primary ordering ---
        st.markdown("---")
        pdf_thresh_only = st.toggle(
            "Samo iznad PDF praga (CORINE prag)",
            value=False,
            on_change=_reset_filters_page,
            help="Zadano su uključene SVE lokacije iz baze (uključujući i one ispod praga te izvan PDF uzorka). Uključite za prikaz samo kandidata iznad CORINE praga (44–68 %).",
        )
        sort_mode = st.selectbox(
            "Sortiraj lokacije po",
            options=["Procijenjena površina (m²), pa osjetljivost", "Osjetljivost skenera (%)"],
            index=0,
            on_change=_reset_filters_page,
            help="Pregledajte sve lokacije poredane prema procijenjenoj aktiviranoj površini ili relativnoj osjetljivosti skenera (nije postotak stvarne sigurnosti).",
        )

        # Pre-filter base pool by threshold toggle so B&W county map counts reflect live criteria
        base_mask = pd.Series(True, index=df_master.index)
        if pdf_thresh_only:
            base_mask &= df_master["is_actionable_latest"]

        # --- Secondary Optional Filters (Collapsed by default to keep sidebar calm) ---
        with st.expander("Dodatni filtri (opcijski)", expanded=False):
            min_cert_pct = st.slider(
                f"Min. {LABELS['certainty'].lower()} (%)",
                min_value=0,
                max_value=100,
                value=0,
                step=1,
                on_change=_reset_filters_page,
                help="Indeks relativne osjetljivosti modela (0–100; nije jamstvo ni 100 % sigurnost). Zadano je 0 kako bi redoslijed bio glavni način pregleda.",
            )
            max_area_raw = df_master["latest_area_m2"].max()
            max_area_data = int(max(1000, math.ceil(_safe_float(max_area_raw, 1000.0) / 100.0) * 100))
            slider_cap = min(max_area_data, 20000)
            min_area_m2 = st.slider(
                "Min. procijenjena aktivirana površina (m²)",
                min_value=0,
                max_value=slider_cap,
                value=0,
                step=100,
                on_change=_reset_filters_page,
                help="Zadano je 0 m² kako bi sve lokacije ostale vidljive prema odabranom redoslijedu.",
            )
            only_decreased = False
            if "has_area_decreased" in df_master.columns:
                only_decreased = st.checkbox(
                    "Samo smanjena površina (≥ 15 % / 0 m²)",
                    value=False,
                    on_change=_reset_filters_page,
                )
            only_dual = st.checkbox(
                "Samo obostrana aktivacija (AW + SkyCLIP)",
                value=False,
                on_change=_reset_filters_page,
            )

            corine_opts = sorted(
                df_master["corine_code"].dropna().unique().tolist(),
                key=lambda c: (c == "0", c),
            )
            corine_name_map = (
                df_master.drop_duplicates("corine_code")
                .set_index("corine_code")["corine_name_hr"]
                .to_dict()
            )
            selected_corine = st.multiselect(
                "Klasa pokrova (CORINE)",
                options=corine_opts,
                format_func=lambda c: f"CLC {c} – {str(corine_name_map.get(c, ''))[:32]}",
                on_change=_reset_filters_page,
            )

            hidden_confounders = st.multiselect(
                "Sakrij vizualne varke (SkyCLIP)",
                options=COMMON_CONFOUNDER_TERMS,
                on_change=_reset_filters_page,
                help="Uklanja lokacije kod kojih SkyCLIP u pozadini bilježi odabrani objekt.",
            )

            search_txt = st.text_input(
                "Pretraži ID ili grad/općinu",
                value="",
                placeholder="npr. 6418 ili Velika Gorica",
                on_change=_reset_filters_page,
            ).strip().lower()

            if min_cert_pct > 0:
                base_mask &= df_master["latest_certainty_pct"] >= float(min_cert_pct)
            if min_area_m2 > 0:
                base_mask &= df_master["latest_area_m2"] >= float(min_area_m2)
            if only_decreased:
                base_mask &= df_master["has_area_decreased"]
            if only_dual and "latest_agreement_tier" in df_master.columns:
                base_mask &= df_master["latest_agreement_tier"] == "DUAL_CONSENSUS"
            if selected_corine:
                base_mask &= df_master["corine_code"].isin(selected_corine)
            if hidden_confounders and "latest_skyclip_context_hr" in df_master.columns:
                ctx_low = df_master["latest_skyclip_context_hr"].fillna("").astype(str).str.lower()
                for term in hidden_confounders:
                    base_mask &= ~ctx_low.str.contains(re.escape(term.lower()), na=False)
            if search_txt:
                id_match = df_master["_cid_str"].str.lower().str.contains(re.escape(search_txt), na=False)
                muni_match = df_master["municipality_hr"].str.lower().str.contains(re.escape(search_txt), na=False)
                base_mask &= id_match | muni_match

        df_pre_geo = df_master[base_mask].copy()
        county_counts = df_pre_geo["county_hr"].value_counts().to_dict()

        # --- Primary Filter 3: Clickable B&W OSM County Map + Cascading JLS ---
        st.markdown("---")
        st.markdown("**Odabir županije (kliknite na kartu)**")

        if geojson_adm1 and geojson_adm1.get("features"):
            fig_map = build_bw_county_map(
                geojson=geojson_adm1,
                county_counts=county_counts,
                selected_county=st.session_state["selected_county"],
            )
            sel_event = st.plotly_chart(
                fig_map,
                use_container_width=True,
                on_select="rerun",
                selection_mode="points",
                key=f"bw_county_map_{st.session_state['map_reset_ver']}",
                config={"displayModeBar": False, "scrollZoom": False},
            )
            clicked_county = _extract_clicked_county(sel_event)
            if clicked_county:
                if st.session_state["selected_county"] == clicked_county:
                    st.session_state["selected_county"] = "ALL"
                else:
                    st.session_state["selected_county"] = clicked_county
                st.session_state["selected_muni"] = "ALL"
                st.session_state["page_idx"] = 0
                st.session_state["map_reset_ver"] += 1
                st.rerun()

        # Keep both dataset counties and map polygon counties selectable
        all_county_options = ["Sve županije"] + sorted(
            set(df_master["county_hr"].unique().tolist()) | set(geo_counties)
        )
        cur_county_disp = (
            "Sve županije"
            if st.session_state["selected_county"] == "ALL"
            else st.session_state["selected_county"]
        )
        if cur_county_disp not in all_county_options:
            cur_county_disp = "Sve županije"
            st.session_state["selected_county"] = "ALL"

        # Sync selectbox widget state cleanly so map clicks / clear buttons stay in sync
        st.session_state["county_selectbox_val"] = cur_county_disp
        st.selectbox(
            "Županija",
            options=all_county_options,
            key="county_selectbox_val",
            on_change=_on_county_select_change,
            format_func=lambda c: (
                f"Sve županije ({_fmt_hr_int(len(df_pre_geo))})"
                if c == "Sve županije"
                else f"{c} ({_fmt_hr_int(county_counts.get(c, 0))})"
            ),
        )

        # Cascading Grad / Općina (JLS) dropdown scoped to selected Županija
        if st.session_state["selected_county"] != "ALL":
            df_county_scope = df_pre_geo[df_pre_geo["county_hr"] == st.session_state["selected_county"]]
            muni_pool = sorted(
                df_master.loc[df_master["county_hr"] == st.session_state["selected_county"], "municipality_hr"]
                .unique()
                .tolist()
            )
        else:
            df_county_scope = df_pre_geo
            muni_pool = sorted(df_pre_geo["municipality_hr"].unique().tolist())

        muni_counts = df_county_scope["municipality_hr"].value_counts().to_dict()
        muni_options = ["Svi gradovi i općine"] + muni_pool
        cur_muni_disp = (
            "Svi gradovi i općine"
            if st.session_state["selected_muni"] == "ALL"
            else st.session_state["selected_muni"]
        )
        if cur_muni_disp not in muni_options:
            cur_muni_disp = "Svi gradovi i općine"
            st.session_state["selected_muni"] = "ALL"

        st.session_state["muni_selectbox_val"] = cur_muni_disp
        st.selectbox(
            "Grad / Općina (JLS)",
            options=muni_options,
            key="muni_selectbox_val",
            on_change=_on_muni_select_change,
            format_func=lambda m: (
                f"Svi gradovi i općine ({_fmt_hr_int(len(df_county_scope))})"
                if m == "Svi gradovi i općine"
                else f"{m} ({_fmt_hr_int(muni_counts.get(m, 0))})"
            ),
        )

        if st.session_state["selected_county"] != "ALL" or st.session_state["selected_muni"] != "ALL":
            if st.button("Očisti odabir područja", use_container_width=True):
                st.session_state["selected_county"] = "ALL"
                st.session_state["selected_muni"] = "ALL"
                st.session_state["map_reset_ver"] += 1
                st.session_state["page_idx"] = 0
                st.rerun()

        # --- Viewer Layout Controls ---
        st.markdown("---")
        view_mode = st.radio(
            "Način pregleda",
            options=["Lista (pomicanje gore/dolje)", "1 po ekranu (listanje)"],
            index=0,
            on_change=_reset_filters_page,
        )
        if view_mode.startswith("Lista"):
            cards_per_page = st.selectbox(
                "Lokacija po stranici",
                options=[1, 3, 5, 8],
                index=1,
                on_change=_reset_filters_page,
            )
        else:
            cards_per_page = 1

        st.caption(f"Izvor: {source_info}")
        if st.button("Uvjeti korištenja i izvori", use_container_width=True, key="sidebar_terms_btn"):
            st.session_state["show_terms_manual"] = True
            st.rerun()

    # ==========================================================================
    # APPLY FINAL JLS FILTER & SORT
    # ==========================================================================
    df_filtered = df_county_scope.copy()
    if st.session_state["selected_muni"] != "ALL":
        df_filtered = df_filtered[df_filtered["municipality_hr"] == st.session_state["selected_muni"]]

    if sort_mode.startswith("Osjetljivost"):
        df_filtered = df_filtered.sort_values(
            ["latest_certainty_pct", "latest_area_m2"],
            ascending=[False, False],
        ).reset_index(drop=True)
    else:
        df_filtered = df_filtered.sort_values(
            ["latest_area_m2", "latest_certainty_pct"],
            ascending=[False, False],
        ).reset_index(drop=True)

    # ==========================================================================
    # MAIN AREA: HEADER (COLLAPSIBLE VIA `focus_mode`) & SCROLLABLE SITE FEED
    # ==========================================================================
    st.markdown('<div id="top-viewer"></div>', unsafe_allow_html=True)

    if not focus_mode:
        st.markdown('<div class="eloo-topbar-accent"></div>', unsafe_allow_html=True)
        st.markdown(f'<h1 class="eloo-title">{html.escape(LABELS["app_title"])}</h1>', unsafe_allow_html=True)
        st.markdown(f'<p class="eloo-subtitle">{html.escape(LABELS["app_subtitle"])}</p>', unsafe_allow_html=True)

        total_ha = float(df_filtered["latest_area_m2"].sum()) / 10_000.0
        n_dec = int(df_filtered["has_area_decreased"].sum()) if "has_area_decreased" in df_filtered.columns else 0
        n_act_filt = int(df_filtered["is_actionable_latest"].sum())
        n_below_filt = len(df_filtered) - n_act_filt
        scope_lbl = (
            st.session_state["selected_muni"]
            if st.session_state["selected_muni"] != "ALL"
            else (st.session_state["selected_county"] if st.session_state["selected_county"] != "ALL" else "Cijela RH")
        )
        thresh_sub = (
            "CORINE prag iz PDF-a"
            if pdf_thresh_only
            else f"Iznad praga: {_fmt_hr_int(n_act_filt)} • Ispod: {_fmt_hr_int(n_below_filt)}"
        )
        area_sub = (
            "Sortirano po osjetljivosti (%)"
            if sort_mode.startswith("Osjetljivost")
            else "Sortirano po procijenjenoj površini (m²)"
        )
        kpi_html = (
            '<div class="eloo-kpi-grid">'
            f'<div class="eloo-kpi-card"><div class="eloo-kpi-lbl">Prikazano lokacija</div>'
            f'<div class="eloo-kpi-val">{_fmt_hr_int(len(df_filtered))}</div>'
            f'<div class="eloo-kpi-sub">{html.escape(thresh_sub)}</div></div>'
            f'<div class="eloo-kpi-card"><div class="eloo-kpi-lbl">Ukupna aktivirana površina</div>'
            f'<div class="eloo-kpi-val">{_fmt_hr_float(total_ha, 1)} ha</div>'
            f'<div class="eloo-kpi-sub">{html.escape(area_sub)}</div></div>'
            f'<div class="eloo-kpi-card"><div class="eloo-kpi-lbl">Smanjena površina / 0 m²</div>'
            f'<div class="eloo-kpi-val">{_fmt_hr_int(n_dec)}</div>'
            f'<div class="eloo-kpi-sub">Pad ≥ 15 % vs. prethodna snimka</div></div>'
            f'<div class="eloo-kpi-card"><div class="eloo-kpi-lbl">Aktivno područje</div>'
            f'<div class="eloo-kpi-val" style="font-size:1.0rem;line-height:1.3;">{html.escape(scope_lbl)}</div>'
            f'<div class="eloo-kpi-sub">Otvorite/zatvorite filtre lijevo</div></div>'
            '</div>'
        )
        st.markdown(kpi_html, unsafe_allow_html=True)

    total_items = len(df_filtered)
    if total_items == 0:
        st.info("Nema lokacija koje odgovaraju odabranim filtrima. Pokušajte sniziti minimalnu površinu ili očistiti odabir JLS-a.")
        return

    total_pages = max(1, math.ceil(total_items / cards_per_page))
    st.session_state["page_idx"] = max(0, min(st.session_state["page_idx"], total_pages - 1))
    p_idx = st.session_state["page_idx"]
    start_i = p_idx * cards_per_page
    end_i = min(total_items, start_i + cards_per_page)

    def _render_pager(key_prefix: str):
        c_prev, c_info, c_next = st.columns([1.2, 2.2, 1.2])
        with c_prev:
            if st.button("▲ Prethodna", key=f"{key_prefix}_prev", disabled=(p_idx <= 0), use_container_width=True):
                st.session_state["page_idx"] = max(0, p_idx - 1)
                st.rerun()
        with c_info:
            st.markdown(
                f"<div style='text-align:center;padding-top:9px;font-size:0.86rem;font-weight:700;'>"
                f"Lokacije {_fmt_hr_int(start_i + 1)}–{_fmt_hr_int(end_i)} od {_fmt_hr_int(total_items)} "
                f"<span style='opacity:0.65;'>(str. {p_idx + 1}/{total_pages})</span></div>",
                unsafe_allow_html=True,
            )
        with c_next:
            if st.button("Sljedeća ▼", key=f"{key_prefix}_next", disabled=(p_idx >= total_pages - 1), use_container_width=True):
                st.session_state["page_idx"] = min(total_pages - 1, p_idx + 1)
                st.rerun()

    _render_pager("top")

    # Slice timeline strictly for the visible site cards on this page
    df_page = df_filtered.iloc[start_i:end_i]
    page_cids = set(df_page["_cid_str"].tolist())
    df_tl_page = df_timeline[df_timeline["_cid_str"].isin(page_cids)]

    for _, site_row in df_page.iterrows():
        cid_s = site_row["_cid_str"]
        site_tl = df_tl_page[df_tl_page["_cid_str"] == cid_s]
        render_site_card(site_row, site_tl)

    st.markdown("<div style='height:8px;'></div>", unsafe_allow_html=True)
    _render_pager("bot")

    # Friendly scroll-back-to-top anchor link for phone users
    st.markdown(
        "<div style='text-align:center;margin-top:12px;'>"
        "<a class='eloo-top-link' href='#top-viewer'>↑ Povratak na vrh</a></div>",
        unsafe_allow_html=True,
    )


if __name__ == "__main__":
    main()
