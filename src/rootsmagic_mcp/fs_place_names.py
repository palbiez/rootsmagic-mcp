"""Conservative search-name cleanup. The input labels remain the evidence."""

from __future__ import annotations

import re

from .fs_places import place_parts, spelling_keys

LEADING_MARKER = re.compile(
    r"^\s*[\[<(]?(of|near|probably|possibly|perhaps|maybe|abt|about|approx|circa|"
    r"vermutlich|wahrscheinlich|wohl|angeblich)\b[)\]>.,:\s]*",
    re.IGNORECASE,
)
UNKNOWN = re.compile(
    r"^(?:unknown|not known|unbekannt|unbestimmt|unspecified|unrecorded|n/?a|\?)$",
    re.IGNORECASE,
)
NEAR = re.compile(r"(?:\s+\(near\s+([^()]+)\)|\s+near\s+(.+))$", re.IGNORECASE)
AREA = re.compile(r"\s+Gemeindefreies Gebiet$", re.IGNORECASE)
CHURCH = re.compile(
    r"\b(katholisch|catholic|evangelisch|protestant(?:isch)?|lutherisch|lutheran)\b",
    re.IGNORECASE,
)
SITE = re.compile(
    r"\b(?:church|parish|chapel|churchyard|cemetery|graveyard|burial ground|kirche|"
    r"pfarrei|pfarramt|friedhof|kirchhof|crofts?|estate|manor|farmhouse|farm|schloss|"
    r"burg|rittergut|vicarage|rectory|parsonage)\b",
    re.IGNORECASE,
)
INTERNAL_OF = re.compile(r"\bof\b", re.IGNORECASE)
LEADING_LOCATION = re.compile(r"^(in|at|from|aus)\s+(.+)$", re.IGNORECASE)
NARRATIVE_TAIL = re.compile(
    r"\s+[-–]\s+(?:probably|possibly|possibly located|presumably|vermutlich|wahrscheinlich)\b",
    re.IGNORECASE,
)
UNCERTAINTY = re.compile(
    r"\b(?:probably|possibly|presumed|unknown|unbekannt|whereabouts|vermutlich|wahrscheinlich)\b",
    re.IGNORECASE,
)

GERMAN_EXONYMS = {
    "cologne": "Köln",
    "munich": "München",
    "nuremberg": "Nürnberg",
    "brunswick": "Braunschweig",
    "ratisbon": "Regensburg",
    "aix-la-chapelle": "Aachen",
    "coblenz": "Koblenz",
    "treves": "Trier",
}
REGION_SPELLINGS = {
    "bavaria": "Bayern",
    "saxony": "Sachsen",
    "lower saxony": "Niedersachsen",
    "westphalia": "Westfalen",
    "north rhine-westphalia": "Nordrhein-Westfalen",
    "prussia": "Preußen",
    "thuringia": "Thüringen",
    "rhineland": "Rheinland",
    "rhineland-palatinate": "Rheinland-Pfalz",
    "hesse": "Hessen",
    "wuertt.": "Württemberg",
    "wuertt": "Württemberg",
    "wrtt": "Württemberg",
    "wrtt.": "Württemberg",
}
GERMAN_REGIONS = {
    "germany",
    "german empire",
    "deutschland",
    "deutsches reich",
    "baden",
    "baden-württemberg",
    "bayern",
    "württemberg",
    "sachsen",
    "niedersachsen",
    "westfalen",
    "nordrhein-westfalen",
    "preußen",
    "thüringen",
    "rheinland-pfalz",
    "hessen",
    "schleswig-holstein",
    "saarland",
    "brandenburg",
}
GERMAN_REGION_KEYS = {key for region in GERMAN_REGIONS for key in spelling_keys(region)}
FOREIGN_COUNTRY_LABELS = {
    "australia",
    "austria",
    "canada",
    "england",
    "france",
    "haiti",
    "italy",
    "poland",
    "scotland",
    "switzerland",
    "united kingdom",
    "united states",
    "united states of america",
    "österreich",
    "frankreich",
    "italien",
    "polen",
    "schweiz",
    "vereinigte staaten",
}


def german_context(parts: tuple[str, ...] | list[str]) -> bool:
    if parts and parts[-1].casefold() in FOREIGN_COUNTRY_LABELS:
        return False
    return any(
        spelling_keys(REGION_SPELLINGS.get(part.casefold(), part)) & GERMAN_REGION_KEYS
        for part in parts[1:]
    )


def search_name(value: str) -> dict:
    """Return a search version, with each removed or translated part labeled."""
    changes = []

    def note(rule: str, original: str, replacement: str = "") -> None:
        changes.append({"rule": rule, "original": original, "replacement": replacement})

    if marker := NARRATIVE_TAIL.search(value):
        note("narrative_tail", value[marker.start() :].strip())
        value = value[: marker.start()]
    parts = [piece.strip() for piece in value.strip(" <>").split(",") if piece.strip()]
    while parts:
        original = parts[0]
        if UNKNOWN.fullmatch(original):
            note("unknown", original)
            parts.pop(0)
        elif match := LEADING_MARKER.match(original):
            cleaned = original[match.end() :].strip()
            note("leading_marker", match[1], cleaned)
            if cleaned:
                parts[0] = cleaned
            else:
                parts.pop(0)
        else:
            break
    denomination = None
    if parts:
        original = parts[0]
        if match := LEADING_LOCATION.fullmatch(original):
            rest = match[2]
            if (
                len(parts) > 1
                and len(rest.split()) <= 6
                and ".." not in rest
                and rest.casefold() != "sea"
                and not re.match(r"^(?:a|an|the)\s", rest, re.IGNORECASE)
            ):
                note("leading_location_marker", match[1], rest)
                parts[0] = rest
                original = rest
        parsed, denomination = place_parts(", ".join(parts))
        if denomination and parsed:
            note("denomination", original, parsed[0])
            parts = list(parsed)
        elif len(parts) > 1 and (church := CHURCH.search(original)):
            denomination = (
                "catholic" if church[0].casefold() in {"katholisch", "catholic"} else "protestant"
            )
            note("church_label", original, parts[1])
            parts.pop(0)
    if parts:
        first = parts[0]
        if match := NEAR.search(first):
            locality = first[: match.start()].strip()
            if locality:
                note("nearby_place", next(x for x in match.groups() if x), locality)
                parts[0] = locality
        if match := AREA.search(parts[0]):
            note("unincorporated_area", match[0].strip(), parts[0][: match.start()])
            parts[0] = parts[0][: match.start()]
        if (
            len(parts) > 1
            and parts[0].casefold() == "castle croft"
            and parts[1].casefold() == "leominster"
        ):
            note("known_site_label", parts[0], parts[1])
            parts.pop(0)
    evidence_terms = [
        part
        for part in parts[1:]
        if not UNKNOWN.fullmatch(part) and not re.fullmatch(r"near(?:\s+.+)?", part, re.IGNORECASE)
    ]
    for part in parts[1:]:
        if part not in evidence_terms:
            note("context_marker", part)
    if parts:
        parts = [parts[0], *evidence_terms]
    if parts and german_context(parts):
        if translated := GERMAN_EXONYMS.get(parts[0].casefold()):
            note("german_exonym", parts[0], translated)
            parts[0] = translated
        for index, term in enumerate(parts[1:], 1):
            if translated := REGION_SPELLINGS.get(term.casefold()):
                rule = (
                    "regional_abbreviation"
                    if term.casefold().rstrip(".") in {"wuertt", "wrtt"}
                    else "regional_translation"
                )
                note(rule, term, translated)
                parts[index] = translated

    indicators = []
    for part in parts:
        if INTERNAL_OF.search(part):
            indicators.append({"rule": "internal_of_kept", "original": part})
        if marker := SITE.search(part):
            indicators.append({"rule": "site_term_review", "original": marker[0], "context": part})
        if marker := UNCERTAINTY.search(part):
            indicators.append(
                {"rule": "uncertainty_review", "original": marker[0], "context": part}
            )
        if re.search(r"\bbei\b", part, re.IGNORECASE):
            indicators.append({"rule": "bei_kept", "original": part})
    return {
        "parts": tuple(parts),
        "denomination": denomination,
        "changes": changes,
        "indicators": indicators,
        "german_context": german_context(parts),
    }
