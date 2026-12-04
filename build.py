"""Build the website dataset from the harmonised 10_ schema effect-size tables.

Reads every CSV in the clean effect-size folder, turns each control-vs-treatment
comparison into one website record, and writes docs/data.js.

    python build.py             # build, and stamp the asset links in index.html
    python build.py --dry-run   # read and report, write nothing

Set SOURCE_DIR below if your copy of the Hub lives somewhere else.
"""

import csv
import glob
import hashlib
import json
import math
import os
import re
import sys
from collections import Counter

# The folder on disk is named "Knowledge Hub"; that is the real OneDrive path
# and has nothing to do with what the website calls itself. Do not rename it.
SOURCE_DIR = os.path.expanduser(
    "~/OneDrive - CGIAR/Alliance-Agroecology Knowledge Hub - General"
    "/Agroecology_Evidence_Hub/02.FOMD/04.metadata_effectsize/03.fomd10_clean"
)
OUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs")
ADM1_DIR = os.path.join(OUT_DIR, "vendor", "adm1")

# The whole dataset goes to the browser as one JavaScript file. The server
# compresses it in transit, so the download is not the issue; parsing it and
# holding it in memory is, and so is drawing a point per record. Past this the
# data needs a different shape, not a bigger file. See knowledge/website.md.
MAX_DATA_MB = 20

# Syntheses the website does not publish yet, and why. Everything in the source
# folder is published unless it is named here, so leaving a synthesis out is a
# decision somebody wrote down rather than something that happened quietly.
# Delete an entry to publish it; build.py will tell you if it no longer fits.
SKIP_SOURCES = {
    "MD_Rosen_24_Effec_Sc":
        "ERA, 87,796 records. Two separate reasons. At 65 MB it is past the "
        "limit above, and the map would need the canvas renderer to stay "
        "usable at that many points. And the effect sizes come from a script "
        "with an open bug: see "
        "knowledge/_meta/log/2026-09-28-02-lnrr-cv-imputation-bug.md. "
        "Measured costs: knowledge/_status/website.md.",
    "MA_Sanch_22_Finan_Ec":
        "Sanchez et al. 2022. Its rows carry no out_domain / out_subdomain yet, "
        "and the site groups every outcome by those two. Publish it when the "
        "clean file has them.",
}

# The source has no region column. These are the UN M49 sub-regions, which is
# why Malawi, Zambia and Zimbabwe sit in Eastern Africa: that is where the UN
# puts them. Every country in ISO3 below has an entry, so a new country in the
# data is never left without a region to filter on.
REGIONS = {
    "Bangladesh": "Southern Asia", "Benin": "Western Africa", "Bolivia": "South America",
    "Brazil": "South America", "Burkina Faso": "Western Africa", "Cameroon": "Middle Africa",
    "China": "Eastern Asia", "Colombia": "South America", "Ethiopia": "Eastern Africa",
    "Ghana": "Western Africa", "Guatemala": "Central America", "India": "Southern Asia",
    "Indonesia": "South-eastern Asia", "Kenya": "Eastern Africa", "Malawi": "Eastern Africa",
    "Mali": "Western Africa", "Mexico": "Central America", "Morocco": "Northern Africa",
    "Mozambique": "Eastern Africa", "Nepal": "Southern Asia", "Niger": "Western Africa",
    "Nigeria": "Western Africa", "Pakistan": "Southern Asia", "Peru": "South America",
    "Philippines": "South-eastern Asia", "Rwanda": "Eastern Africa", "Senegal": "Western Africa",
    "South Africa": "Southern Africa", "Tanzania": "Eastern Africa", "Tunisia": "Northern Africa",
    "Uganda": "Eastern Africa", "Vietnam": "South-eastern Asia", "Zambia": "Eastern Africa",
    "Zimbabwe": "Eastern Africa", "Dominican Republic": "Caribbean",
    "Ivory Coast": "Western Africa",
}


def continent(region):
    """'Eastern Africa' -> 'Africa'. The top level of the Location filter."""
    if region.endswith("Africa"):
        return "Africa"
    if region.endswith("America") or region == "Caribbean":
        return "Americas"
    if region.endswith("Asia"):
        return "Asia"
    if region.endswith("Europe"):
        return "Europe"
    return "Oceania" if region else ""

# Terms that mark the conventional side of a comparison. The website always shows
# the agroecological arm as the practice, so when the source put one of these on
# its treatment side the two arms are swapped before anything is computed. When
# both arms carry one (no fertiliser against mineral fertiliser, say) neither is
# agroecological and the row is set aside rather than published.
#
# The list follows knowledge/control_treatment_scoring.md, Gliessman level 0,
# including its rule that the mere absence of an input is not agroecology. That
# document is a draft for Andrea to ratify; the build prints every swap and
# every row set aside so the list can be checked against the data.
COMPARATOR_TERMS = frozenset([
    # diversification
    "Monoculture",
    # tillage
    "Conventional Tillage",
    # nutrients: synthetic inputs, and no inputs at all
    "Inorganic Fertilizer", "External input dependency", "No Fertilizers Applied",
    # pests ("Pest chemical control" is what the November sources call it)
    "Synthetic pesticide", "Pest chemical control",
    # biomass
    "Plastic mulch", "No mulch",
    # water: irrigation on its own is not a practice choice on the gradient
    "Irrigation", "Full irrigation", "No irrigation",
    # other absences
    "Unimproved variety", "No Inoculation", "No liming", "No Soil Conservation Structure",
    # a tree monoculture, the comparator of Paut's agroforestry pairs
    "Timber plantation",
])
# Left out on purpose: "Natural Fallow" (a rest period, the temporal arm in
# Jones) and "No Chemical Applied" (its pairs carry Inoculants on the same side).

# Natural and semi-natural habitats are not farming. A practice compared with
# one of these is answering a different question from a practice compared with
# conventional farming, so the comparison is marked and never pooled silently.
# A pair with a habitat on one side and conventional farming, or another
# habitat, on the other has no agroecological practice in it at all; it is set
# aside, like the lateral pairs.
HABITATS = frozenset(["Natural habitat", "Semi-natural habitat"])

# What the practice was compared with, in the words the site uses.
VS_FARMING = "Conventional practice"
VS_HABITAT = "Natural or semi-natural habitat"
VS_AGRO = "Another agroecological practice"

# Which way is good, per sub-indicator, copied out of the ontology workbook by
# tools/fetch_outcome_signs.py: 'p' means a higher value is better, 'n' that a
# lower one is. The website needs it to say "did better" rather than "came out
# higher": a lower cost is better, a lower pest count is better.
SIGNS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "outcome_signs.csv")


def load_signs():
    signs = {}
    with open(SIGNS_FILE, newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            signs[row["subindicator"]] = {"p": 1, "n": -1}.get(row["sign"], 0)
    return signs


SIGNS = load_signs()

# Sub-indicators the ontology leaves without a Sign, read the obvious way here
# until the workbook is completed. Lolita maintains the workbook.
SIGN_FIXES = {
    "Damage caused by pest": -1,
    "Soil Available Phosphorus": 1,
    "Soil Available Potassium": 1,
    "Energy Use Efficiency": 1,
}

# The ontology marks Abundance as "higher is better", which depends on what was
# counted. More weeds or more pests is worse; more natural enemies, detritivores
# or anything else is better; an abundance with no organism named has no
# direction and is left out of "did better".
BAD_ORGANISMS = frozenset(["Pests", "Weeds"])


def direction(sub_indicator, indicator, group):
    """+1 when a higher value is better, -1 when a lower one is, 0 when unknown."""
    if indicator == "Abundance":
        if not group:
            return 0
        return -1 if group in BAD_ORGANISMS else 1
    return SIGN_FIXES.get(sub_indicator) or SIGNS.get(sub_indicator, 0)

# Country -> ISO3, for the regional boundary files in docs/vendor/adm1/.
# This is the only copy: tools/fetch_boundaries.py imports it to know what to
# download, and write_iso3() below hands it to the browser as docs/iso3.js.
ISO3 = {
    "Colombia": "COL", "Ethiopia": "ETH", "Guatemala": "GTM", "India": "IND",
    "Kenya": "KEN", "Malawi": "MWI", "Mexico": "MEX", "Peru": "PER",
    "South Africa": "ZAF", "Tunisia": "TUN", "Vietnam": "VNM", "Zambia": "ZMB",
    "Bangladesh": "BGD", "Benin": "BEN", "Bolivia": "BOL", "Brazil": "BRA",
    "Burkina Faso": "BFA", "Cameroon": "CMR", "China": "CHN", "Ghana": "GHA",
    "Indonesia": "IDN", "Mali": "MLI", "Morocco": "MAR", "Mozambique": "MOZ",
    "Nepal": "NPL", "Niger": "NER", "Nigeria": "NGA", "Pakistan": "PAK",
    "Philippines": "PHL", "Rwanda": "RWA", "Senegal": "SEN", "Tanzania": "TZA",
    "Uganda": "UGA", "Zimbabwe": "ZWE", "Dominican Republic": "DOM", "Ivory Coast": "CIV",
}

# Practice themes, in the order we prefer them. The first theme whose two sides
# differ is the contrast the record is about.
THEMES = [
    "variety_management",
    "breed_animal",
    "planting_management",
    "diversification_spatial",
    "diversification_temporal",
    "soil_management",
    "nutrient_management",
    "pest_management",
    "water_management",
    "biomass_management",
    "postharvest",
    "harvest",
]

# Where each source theme sits in the practice filter: (family, type). The
# families and the types under Crop management are the ones the team's review
# of December 2026 lists; a family with no types is two levels deep.
PRACTICE_TREE = {
    "variety_management":       ("Crop management", "Genetic improvement"),
    "planting_management":      ("Crop management", "Planting method"),
    "diversification_spatial":  ("Crop management", "Spatial diversification"),
    "diversification_temporal": ("Crop management", "Temporal diversification"),
    "harvest":                  ("Crop management", "Harvesting method"),
    "postharvest":              ("Crop management", "Postharvest method"),
    "breed_animal":             ("Animal management", ""),
    "soil_management":          ("Soil management", ""),
    "nutrient_management":      ("Nutrient management", ""),
    "pest_management":          ("Pest management", ""),
    "water_management":         ("Water management", ""),
    "biomass_management":       ("Biomass management", ""),
}

# FAO food groups, in the shorter words the Commodity filter uses.
COMMODITY_GROUPS = {
    "Cereals": "Cereals",
    "Leguminous crops": "Legumes",
    "N Fix Tree": "Trees",
    "No N Fix Tree": "Trees",
    "Fruit and nuts": "Fruit and nuts",
    "Vegetables and melons": "Vegetables",
    "Root tuber crops with high starch or inulin content": "Roots and tubers",
    "Oilseed crops and oleaginous fruits": "Oilseeds",
    "Stimulant, spice and aromatic crops": "Stimulants and spices",
    "Grasses and other fodder crops": "Fodder",
    "Sugar crops": "Sugar crops",
    "Fibre crops": "Fibre crops",
    "Medicinal, aromatic, pesticidal or similar crops": "Medicinal and aromatic",
    "Other crops": "Other crops",
}

# Crops that only ever appear in mixtures, so learn_groups() cannot place them.
CROP_GROUP_FIXES = {
    "Silverleaf": "Fodder", "Napier Grass": "Fodder", "Pennisetum purpureum": "Fodder",
    "Grass Unspecified": "Fodder", "Native legumes": "Legumes",
    "Citrus spp.": "Fruit and nuts", "Banana Sweet": "Fruit and nuts", "Musa sp.": "Fruit and nuts",
    "Cocos nucifera": "Fruit and nuts", "Avocado": "Fruit and nuts", "Orange": "Fruit and nuts",
    "Cocoa": "Stimulants and spices",
    "Inga vera": "Trees", "Inga jinicuil": "Trees", "Inga spuria": "Trees", "Inga micheliana": "Trees",
    "Maesopsis eminii": "Trees", "Erythrina indica": "Trees", "Erythrina poeppigiana": "Trees",
    "Spathodea campanulata": "Trees", "Trema micrantha": "Trees", "Tapirira mexicana": "Trees",
    "Calycophyllum spruceanum": "Trees", "Dipteryx sp.": "Trees", "Tabebuia sp.": "Trees",
}

SPECIES_SPLIT = re.compile(r"\s*[-/]\s*|\.\.")


def species(cell):
    """'Maize-Common Bean' or 'Maize/Sesbania sesban' -> ['Maize', 'Common Bean'].

    The schema joins the crops and trees on one arm with '-' (grown together)
    or '/' (one after the other).
    """
    names = [n.strip() for n in SPECIES_SPLIT.split(clean(cell)) if n.strip()]
    return list(dict.fromkeys(n for n in names if n not in ("NA", "Unspecified")))


def learn_groups(rows):
    """Which food group each crop belongs to, learned from the rows themselves.

    The source gives the crops on an arm and the FAO groups on that arm in two
    separate cells that do not line up one to one. An arm with a single crop
    and a single group is unambiguous, so those pairs are the lookup.
    """
    arms = []
    for row in rows:
        for side in ("C", "T"):
            crops = species(row.get(side + "_crop_tree_diversity"))
            fao = {COMMODITY_GROUPS.get(g, g)
                   for g in clean(row.get(side + "_crop_tree_FAO_Food_Group")).split("..") if g}
            if crops and fao:
                arms.append((crops, fao))
    groups = {}
    for crops, fao in arms:
        if len(crops) == 1 and len(fao) == 1:
            groups.setdefault(crops[0], next(iter(fao)))
    # Then the mixtures: when every crop on an arm but one is known and one
    # group is left unexplained, that group belongs to that crop. Repeat until
    # nothing more can be worked out.
    changed = True
    while changed:
        changed = False
        for crops, fao in arms:
            unknown = [n for n in crops if n not in groups]
            spare = fao - {groups[n] for n in crops if n in groups}
            if len(unknown) == 1 and len(spare) == 1:
                groups[unknown[0]] = next(iter(spare))
                changed = True
            elif unknown and len(fao) == 1:
                for n in unknown:
                    groups[n] = next(iter(fao))
                changed = True
    for name, group in CROP_GROUP_FIXES.items():
        groups.setdefault(name, group)
    return groups


def number(text):
    """A float, or None when the cell is blank or not a number.

    The schema separates multiple values with '..' (a site spanning a range of
    coordinates, for instance); we take the first one.
    """
    if text is None:
        return None
    try:
        return float(str(text).split("..")[0])
    except ValueError:
        return None


def first(text):
    """The first value of a '..' separated cell, stripped.

    A row that covers several sites lists one country per site, joined the same
    way the coordinates are. We plot the first coordinate, so we take the first
    country with it; otherwise the cell reads 'Malawi..Malawi..Malawi'.
    """
    if not text:
        return ""
    return str(text).split("..")[0].strip()


def clean(text):
    """A cell as text, with the schema's two ways of saying 'nothing' removed."""
    text = (text or "").strip()
    return "" if text in ("NA", "Unspecified") else text


def split_sides(cell):
    """'C: Monoculture_vs_T: Agroforestry' -> ('Monoculture', 'Agroforestry')."""
    if not cell or "_vs_" not in cell:
        return None
    control, treatment = cell.split("_vs_", 1)
    return re.sub(r"^C:\s*", "", control), re.sub(r"^T:\s*", "", treatment)


def terms(label):
    """'Intercropping + Mulching' -> {'Intercropping', 'Mulching'}."""
    return {t.strip() for t in label.split(" + ") if t.strip()}


def contrast(row):
    """The two arms of the comparison, as the source labelled them.

    Works through THEMES and takes the first one whose two sides differ. Each
    arm gets a label (the first term of a '+' joined list), the full detail
    from the matching *_practice column, and the set of every term seen on
    that side in either column, which is what orient() reads.
    """
    for theme in THEMES:
        sides = split_sides(row.get(theme + "_theme"))
        if not sides or sides[0] == sides[1]:
            continue
        control, treatment = sides
        detail = split_sides(row.get(theme + "_practice")) or (control, treatment)
        return {
            "theme": theme,
            "C": {"label": control.split(" + ")[0], "detail": detail[0],
                  "terms": terms(control) | terms(detail[0])},
            "T": {"label": treatment.split(" + ")[0], "detail": detail[1],
                  "terms": terms(treatment) | terms(detail[1])},
        }
    return None


def orient(sides):
    """Which way round to publish the arms: 'keep', 'swap', 'lateral' or 'no practice'.

    The practice is always the agroecological arm. If only the source's
    treatment carries a conventional term, the arms are the wrong way round
    for us and are swapped. If both do, neither arm is agroecological: the
    comparison is lateral, set aside and not published. A habitat is never
    the practice: against farming it is the comparator, and against
    conventional farming or another habitat there is no practice at all.
    """
    c_conv = bool(sides["C"]["terms"] & COMPARATOR_TERMS)
    t_conv = bool(sides["T"]["terms"] & COMPARATOR_TERMS)
    c_hab = bool(sides["C"]["terms"] & HABITATS)
    t_hab = bool(sides["T"]["terms"] & HABITATS)
    if (c_hab and t_hab) or (c_hab and t_conv) or (t_hab and c_conv):
        return "no practice"
    if t_hab:
        return "swap"
    if c_hab:
        return "keep"
    if t_conv and c_conv:
        return "lateral"
    if t_conv:
        return "swap"
    return "keep"


def std_dev(row, side):
    """The standard deviation, converting standard errors back with sqrt(n).

    About two thirds of records report no usable dispersion; those give None.
    """
    spread = number(row.get(side + "_out_var_value"))
    n = number(row.get(side + "_out_sample_size"))
    metric = row.get(side + "_out_var_metric") or ""
    if not spread:  # a blank cell, or a reported zero, means no usable dispersion
        return None
    if metric.startswith("SD"):
        return spread
    if metric.startswith(("SE", "SEM")) and n:
        return spread * math.sqrt(n)
    return None  # IQR, confidence intervals and 'Unspecified' are not convertible


def log_ratio_se(c_mean, c_sd, c_n, t_mean, t_sd, t_n):
    """Standard error of ln(T/C), or None when dispersion is missing."""
    if None in (c_sd, t_sd, c_n, t_n) or not c_n or not t_n or not t_mean:
        return None
    return math.sqrt(t_sd**2 / (t_n * t_mean**2) + c_sd**2 / (c_n * c_mean**2))


TRAILING_INITIALS = re.compile(r"\s+(?:[A-Z]\.)+$")


def doi(text):
    """A bare DOI where the source has one; whatever else it wrote (an ISSN) as it is."""
    text = clean(text)
    if text.lower() in ("nd", "n.d."):
        return None
    return re.sub(r"^https?://(dx\.)?doi\.org/", "", text) or None


def study_label(authors, year, study_id=""):
    """'Armbrecht I., Perfecto I.' + 2007 -> 'Armbrecht et al. 2007'.

    The two sources spell authors differently, so take the first name listed
    and drop any initials that trail the surname.
    """
    if not authors:
        # the source lost the reference; the study code still names it:
        # 'JA_Gebru_15_Eval_Jo' -> 'Gebru et al. 2015'
        parts = (study_id or "").split("_")
        if len(parts) > 2 and parts[2].isdigit():
            return f"{parts[1]} et al. {('20' if int(parts[2]) <= 30 else '19') + parts[2]}"
        return str(year or study_id or "")
    surname = TRAILING_INITIALS.sub("", authors.split(",")[0].strip())
    return f"{surname} et al. {year}".strip()


def make_record(row, synthesis, serial, groups):
    """One website record and how it was oriented, or why there is none.

    Returns (status, record). The status is 'kept' or 'swapped' when there is
    a record, and 'no contrast', 'incomplete', 'lateral' or 'no practice'
    when there is not.
    """
    sides = contrast(row)
    if sides is None:
        return "no contrast", None
    decision = orient(sides)

    # Read the arms through these prefixes, so a swapped comparison is computed
    # the right way round from the start instead of being corrected afterwards.
    c, t = ("T", "C") if decision == "swap" else ("C", "T")
    arm = lambda side, column: row.get(side + column)  # noqa: E731
    either = lambda column: clean(arm(t, column)) or clean(arm(c, column))  # noqa: E731

    lat, lon = number(either("_site_latitude")), number(either("_site_longitude"))
    c_mean, t_mean = number(arm(c, "_out_value")), number(arm(t, "_out_value"))
    # A record needs a place, a positive control to divide by, and a treatment.
    if lat is None or lon is None or not c_mean or c_mean <= 0 or t_mean is None:
        return "incomplete", None
    if decision in ("lateral", "no practice"):
        return decision, None

    c_sd, t_sd = std_dev(row, c), std_dev(row, t)
    c_n, t_n = number(arm(c, "_out_sample_size")), number(arm(t, "_out_sample_size"))
    ln_rr = math.log(t_mean / c_mean) if t_mean > 0 else None
    se = log_ratio_se(c_mean, c_sd, c_n, t_mean, t_sd, t_n)
    country = first(either("_country"))
    region = REGIONS.get(country, "")
    # what is grown or kept on each arm: crops and trees, then animals
    t_animals, c_animals = species(arm(t, "_animal_diversity")), species(arm(c, "_animal_diversity"))
    t_crops = species(arm(t, "_crop_tree_diversity")) + t_animals
    c_crops = species(arm(c, "_crop_tree_diversity")) + c_animals
    crops = list(dict.fromkeys(t_crops + c_crops))
    family, kind = PRACTICE_TREE[sides["theme"]]
    practice, comparator = (sides["C"], sides["T"]) if decision == "swap" else (sides["T"], sides["C"])
    status = "swapped" if decision == "swap" else "kept"
    compared_with = (VS_HABITAT if comparator["terms"] & HABITATS
                     else VS_FARMING if comparator["terms"] & COMPARATOR_TERMS
                     else VS_AGRO)

    # yi is the effect size the analysis uses, turned so that positive always
    # means the agroecological arm did better; vi is its variance. lnRR stays
    # as ln(T/C) so the download still holds the raw ratio.
    outcome, sub_outcome = clean(row.get("out_indicator")), clean(row.get("out_subindicator"))
    group = clean(first(row.get("bio_func_group")))
    way = direction(sub_outcome, outcome, group)
    yi = None if ln_rr is None or way == 0 else round(ln_rr * way, 4)
    sub_domain = clean(row.get("out_subdomain"))
    # What the outcome was measured on. For biodiversity it is the organisms
    # counted. For the rest the source has no column, so it is the crops the
    # two arms share: bean yield in a maize and bean intercrop against sole
    # bean was measured on bean. Empty when the arms share nothing.
    shared = [n for n in t_crops if n in c_crops]
    measured_on = group if sub_domain == "Biodiversity" else ", ".join(shared)

    return status, {
        "id": f"{synthesis}_{serial}",
        "study_id": row.get("study_id"),
        "synthesis": synthesis,
        "study": study_label(clean(row.get("authors")), clean(row.get("year")), row.get("study_id")),
        "year": int(number(row.get("year")) or 0) or None,
        "doi": doi(row.get("doi")),
        "journal": clean(row.get("journal")) or None,
        "title": clean(row.get("title")) or None,
        "country": country,
        "region": region,
        "continent": continent(region),
        "site": either("_site_id") or None,
        "lat": round(lat, 4),
        "lon": round(lon, 4),
        "practice": practice["label"],
        "practiceDetail": practice["detail"],
        "practiceFamily": family,
        "practiceType": kind,
        "comparator": comparator["label"],
        "comparatorDetail": comparator["detail"],
        "comparatorType": compared_with,
        "practiceCommodity": ", ".join(t_crops),
        "comparatorCommodity": ", ".join(c_crops),
        # every crop, tree and animal on either arm, and the group of each:
        # these two lists are what the Commodity filter reads
        "crops": crops,
        "commodityGroups": list(dict.fromkeys(
            "Livestock" if n in t_animals or n in c_animals else groups.get(n, "Other crops")
            for n in crops)),
        "commodityType": "Livestock" if (t_animals or c_animals) else "Crop",
        "domain": clean(row.get("out_domain")),
        "subDomain": sub_domain,
        "outcome": outcome,
        "outcomeDetail": sub_outcome or None,
        "group": group,
        "measuredOn": measured_on,
        "unit": either("_out_subindicator_unit") or None,
        "cMean": c_mean,
        "cSD": c_sd,
        "cN": c_n,
        "tMean": t_mean,
        "tSD": t_sd,
        "tN": t_n,
        # the effect size the analysis assigns to this outcome, as the source
        # recorded it; the site computes lnRR for every row regardless
        "esType": clean(row.get("out_effect_size_type")),
        "lnRR": None if ln_rr is None else round(ln_rr, 4),
        "direction": way,
        "yi": yi,
        "se": _round(se, 4),
        "vi": None if se is None else round(se * se, 6),
        "value": round((t_mean - c_mean) / c_mean * 100, 1),
        "years": number(row.get("exp_duration")),
        "swapped": decision == "swap",
    }


def _round(value, places):
    return None if value is None else round(value, places)


def synthesis_name(path):
    """'fomd10_clean_MD_Jones_21_A glo_Sc.csv' -> 'MD_Jones_21_A glo_Sc'."""
    return os.path.basename(path).replace("fomd10_clean_", "").replace(".csv", "")


def read_rows(path):
    with open(path, newline="", encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


def read_source(path, groups):
    """Every record we can build from one source synthesis.

    Prints what happened to the rows as it goes: how many were swapped and
    how many set aside, and which pairs of arms those were, so the
    COMPARATOR_TERMS list can be checked against the data every time.
    """
    synthesis = synthesis_name(path)
    records, tally = [], Counter()
    pairs = {"swapped": Counter(), "lateral": Counter(), "no practice": Counter()}
    for row in read_rows(path):
        status, record = make_record(row, synthesis, len(records) + 1, groups)
        tally[status] += 1
        if record:
            records.append(record)
        if status in pairs:
            sides = contrast(row)
            pairs[status][(sides["C"]["label"], sides["T"]["label"])] += 1

    print(f"  {synthesis}: {len(records)} records "
          f"({tally['kept']} as the source had them, {tally['swapped']} swapped); "
          f"{tally['lateral']} set aside as lateral, {tally['no practice']} with no agroecological "
          f"practice; {tally['incomplete'] + tally['no contrast']} unusable")
    for status, note in (("swapped", "swapped"), ("lateral", "set aside, lateral"),
                         ("no practice", "set aside, no practice")):
        for (control, treatment), n in pairs[status].most_common():
            print(f"      {n:4d} {note}: source control '{control}' vs treatment '{treatment}'")
    return records


HEADER = """/* Agroecology Evidence Hub, website dataset. Generated by build.py, do not edit.
   One record = one comparison between an agroecological practice (T) and its
   comparator (C), a conventional practice or a natural or semi-natural habitat,
   for one outcome in one primary study. practice is always the
   agroecological arm; swapped is true where the source had the arms the other
   way round and build.py turned them.
   lnRR      = log response ratio, ln(T/C), as computed from the two means.
   direction = +1 where a higher value is better, -1 where a lower one is, 0 unknown.
   yi        = lnRR x direction: the effect size, positive when T did better. Null when
               direction is unknown. se and vi are its standard error and variance;
               null where no dispersion was reported.
   value     = percentage change of T against C, kept for the download only. */
window.KH_DATA = """

CSV_COLUMNS = [
    "id", "study_id", "synthesis", "study", "year", "doi", "journal", "title",
    "country", "region", "continent", "site", "lat", "lon",
    "practice", "practiceDetail", "practiceFamily", "practiceType",
    "comparator", "comparatorDetail", "comparatorType",
    "practiceCommodity", "comparatorCommodity", "commodityType", "commodityGroups",
    "domain", "subDomain", "outcome", "outcomeDetail", "measuredOn", "unit",
    "tMean", "tSD", "tN", "cMean", "cSD", "cN",
    "esType", "lnRR", "direction", "yi", "se", "vi", "value", "years", "swapped",
]


SOURCES_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sources.csv")


def source_table(records):
    """One line per published synthesis, for the Contributors page.

    The counts come from the records. The reference and the licence are kept
    by hand in sources.csv, next to this script; a synthesis missing from that
    file is listed under its code name so the gap shows on the page.
    """
    known = {}
    if os.path.exists(SOURCES_FILE):
        with open(SOURCES_FILE, newline="", encoding="utf-8") as handle:
            known = {row["synthesis"]: row for row in csv.DictReader(handle)}
    table = []
    for name in sorted({r["synthesis"] for r in records}):
        mine = [r for r in records if r["synthesis"] == name]
        info = known.get(name, {})
        table.append({
            "synthesis": name,
            "reference": info.get("reference") or name,
            "licence": info.get("licence") or "to be confirmed",
            "studies": len({r["study_id"] for r in mine}),
            "comparisons": len(mine),
        })
    return table


def write_outputs(records):
    """Write docs/data.js and docs/data.csv, or (None, None) if they are too big.

    Refusing leaves the last dataset that fit in place, so the site keeps
    working while somebody deals with the size.
    """
    os.makedirs(OUT_DIR, exist_ok=True)
    body = (HEADER + json.dumps(records, separators=(",", ":")) + ";\n"
            "/* column order of the download, the same as data.csv */\n"
            "window.KH_COLUMNS = " + json.dumps(CSV_COLUMNS) + ";\n"
            "/* the published syntheses, for the Contributors page */\n"
            "window.KH_SOURCES = " + json.dumps(source_table(records), ensure_ascii=False) + ";\n")

    megabytes = len(body.encode("utf-8")) / 1e6
    if megabytes > MAX_DATA_MB:
        print(f"\nSTOPPED. data.js would be {megabytes:.0f} MB, over the "
              f"{MAX_DATA_MB} MB limit, so nothing was written.")
        print(f"  {len(records)} records is more than one file should carry. The "
              "server compresses")
        print("  it, so the download is smaller than this, but every visitor still "
              "parses all")
        print("  of it and holds it in memory before the map draws.")
        print("  The site still has the last dataset that fit.")
        return None, None

    js_path = os.path.join(OUT_DIR, "data.js")
    with open(js_path, "w", encoding="utf-8") as handle:
        handle.write(body)

    csv_path = os.path.join(OUT_DIR, "data.csv")
    with open(csv_path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        writer.writerows({k: "; ".join(r[k]) if isinstance(r[k], list) else r[k]
                          for k in CSV_COLUMNS} for r in records)

    return js_path, csv_path


def write_iso3():
    """Write the country -> ISO3 table the browser needs, as docs/iso3.js.

    app.js uses it to pick the right file out of vendor/adm1/. Generating it
    from the table above means there is one list, not two that drift apart.
    """
    path = os.path.join(OUT_DIR, "iso3.js")
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write("/* Country -> ISO3, for the boundary files in vendor/adm1/.\n"
                     "   Generated by build.py, do not edit. */\n"
                     "window.KH_ISO3 = "
                     + json.dumps(ISO3, indent=2, sort_keys=True) + ";\n")
    return path


def check_boundaries(records):
    """Say which countries the map cannot outline, so it is never a surprise.

    A country needs a code in ISO3 above and a file in docs/vendor/adm1/.
    Both gaps print the command that fixes them.
    """
    countries = sorted({r["country"] for r in records if r["country"]})
    have = {n[:-5] for n in os.listdir(ADM1_DIR)} if os.path.isdir(ADM1_DIR) else set()
    unknown = [c for c in countries if c not in ISO3]
    missing = sorted({ISO3[c] for c in countries if c in ISO3 and ISO3[c] not in have})

    if unknown:
        print(f"\n{len(unknown)} countries in the data have no ISO3 code in build.py:")
        print("  " + ", ".join(unknown))
    if missing:
        print(f"\n{len(missing)} boundary files are missing. To fetch them:")
        print("  python tools/fetch_boundaries.py " + " ".join(missing))
    if not unknown and not missing:
        print(f"\nAll {len(countries)} countries in the data have a boundary file.")



# Files index.html links to. Each gets a tag built from its own contents.
ASSETS = ["styles.css", "explore.css", "data.js", "iso3.js", "i18n.js", "vocab.js",
          "app.js"]


def stamp_assets():
    """Tag each asset link in index.html with a hash of that file's contents.

    Browsers cache by URL. An unchanged file keeps its tag and stays cached;
    a changed file gets a new tag and is fetched again straight away. Doing it
    from the contents means nobody has to remember to bump a version number.
    """
    page = os.path.join(OUT_DIR, "index.html")
    html = open(page, encoding="utf-8").read()
    for name in ASSETS:
        path = os.path.join(OUT_DIR, name)
        if not os.path.exists(path):
            continue
        tag = hashlib.md5(open(path, "rb").read()).hexdigest()[:8]
        html = re.sub(r'"' + re.escape(name) + r'(\?v=[0-9a-f]+)?"', f'"{name}?v={tag}"', html)
    open(page, "w", encoding="utf-8", newline="\n").write(html)
    print(f"Stamped {len(ASSETS)} asset links in {page}")


def main():
    dry_run = "--dry-run" in sys.argv[1:]
    sources = sorted(glob.glob(os.path.join(SOURCE_DIR, "*.csv")))
    if not sources:
        raise SystemExit(f"No source CSVs found in {SOURCE_DIR}")

    skipped = [p for p in sources if synthesis_name(p) in SKIP_SOURCES]
    sources = [p for p in sources if synthesis_name(p) not in SKIP_SOURCES]

    print(f"Reading {len(sources)} source syntheses:")
    # one lookup for all sources: a crop met alone in one synthesis names its
    # group for the mixtures of another
    groups = learn_groups([row for path in sources for row in read_rows(path)])
    records = [r for path in sources for r in read_source(path, groups)]
    other = Counter(n for r in records for n in r["crops"] if n not in groups)
    if other:
        print(f"\n{len(other)} crops have no food group that can be worked out, and sit under "
              "'Other crops': " + ", ".join(f"{n} ({k})" for n, k in other.most_common(25)))

    for path in skipped:
        name = synthesis_name(path)
        print(f"\nNot published: {name}")
        print("  " + SKIP_SOURCES[name])
    countries = {r["country"] for r in records}
    print(f"\n{len(records)} records, {len(countries)} countries")
    by_type = Counter(r["comparatorType"] for r in records)
    print("  compared with: " + ", ".join(f"{k} {n}" for k, n in by_type.most_common()))

    unknown = Counter(r["outcomeKey"] if "outcomeKey" in r else
                      r["outcome"] + (" / " + r["group"] if r["group"] else "")
                      for r in records if r["direction"] == 0)
    if unknown:
        print(f"\n{sum(unknown.values())} comparisons have no direction (neither higher nor lower "
              "is known to be better), so they colour grey and sit outside 'did better':")
        for name, n in unknown.most_common():
            print(f"  {n:5d}  {name}")
    no_sign = sorted({r["outcomeDetail"] for r in records
                      if r["outcomeDetail"] and r["outcome"] != "Abundance"
                      and not SIGNS.get(r["outcomeDetail"]) and r["outcomeDetail"] not in SIGN_FIXES})
    if no_sign:
        print(f"\n{len(no_sign)} sub-indicators in the data have no Sign in the ontology and no entry in "
              "SIGN_FIXES:")
        print("  " + "; ".join(no_sign))

    print("\n  domain > sub-domain > outcome:")
    for (d, sd, o), n in sorted(Counter((r["domain"], r["subDomain"], r["outcome"]) for r in records).items()):
        print(f"    {n:5d}  {d or '(none)'} > {sd or '(none)'} > {o}")
    print("  practice family > type > practice:")
    for (f, k, pr), n in sorted(Counter((r["practiceFamily"], r["practiceType"], r["practice"])
                                        for r in records).items()):
        print(f"    {n:5d}  {f} > {k or '-'} > {pr}")
    print("  practice vs comparator [type]:")
    for (pr, cm, ty), n in Counter((r["practice"], r["comparator"], r["comparatorType"])
                                   for r in records).most_common():
        print(f"    {n:5d}  {pr}  vs  {cm}  [{ty}]")
    print("  commodity groups: " + ", ".join(
        f"{k} {n}" for k, n in Counter(g for r in records for g in r["commodityGroups"]).most_common()))
    no_region = sorted(c for c in countries if c not in REGIONS)
    if no_region:
        print(f"\n{len(no_region)} countries have no entry in REGIONS, so the region "
              "filter cannot reach them:")
        print("  " + ", ".join(no_region))
    check_boundaries(records)

    if dry_run:
        print("\nDry run: nothing written.")
        return

    js_path, csv_path = write_outputs(records)
    if js_path:
        print(f"Wrote {js_path}")
        print(f"Wrote {csv_path}")
    print(f"Wrote {write_iso3()}")
    stamp_assets()
    if not js_path:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
