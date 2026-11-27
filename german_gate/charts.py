"""Reference tables shown under an explanation. Claude only picks the table and the cell to highlight
(ExamItem.chart / chart_case / chart_gender); the German in the tables is fixed here so it is always right."""
from __future__ import annotations

CASES = ["nom", "akk", "dat", "gen"]
CASE_LABELS = {"nom": "Nominativ", "akk": "Akkusativ", "dat": "Dativ", "gen": "Genitiv"}
GENDERS = ["m", "f", "n", "pl"]
GENDER_LABELS = {"m": "masculine", "f": "feminine", "n": "neuter", "pl": "plural"}


def _by_case(title, note, rows):
    """rows: {case: [m, f, n, pl]} -> a case x gender table."""
    return {
        "title": title, "note": note,
        "cols": [("", "")] + [(g, GENDER_LABELS[g]) for g in GENDERS],
        "rows": [(c, [CASE_LABELS[c], *rows[c]]) for c in CASES],
    }


CHARTS = {
    "definite_article": _by_case(
        "The definite article: der / die / das", "Dative plural nouns add -n (den Kindern); masc./neuter genitive nouns add -(e)s.",
        {"nom": ["der", "die", "das", "die"], "akk": ["den", "die", "das", "die"],
         "dat": ["dem", "der", "dem", "den"], "gen": ["des", "der", "des", "der"]}),
    "indefinite_article": _by_case(
        "ein / kein / mein …", "ein has no plural; kein, mein, dein, sein, ihr, unser … take the same endings and do have one.",
        {"nom": ["ein", "eine", "ein", "keine"], "akk": ["einen", "eine", "ein", "keine"],
         "dat": ["einem", "einer", "einem", "keinen"], "gen": ["eines", "einer", "eines", "keiner"]}),
    "adjective_weak": _by_case(
        "Adjective endings after der / die / das (dieser, jeder …)", "Only 5 cells are -e; everything else is -en.",
        {"nom": ["-e", "-e", "-e", "-en"], "akk": ["-en", "-e", "-e", "-en"],
         "dat": ["-en", "-en", "-en", "-en"], "gen": ["-en", "-en", "-en", "-en"]}),
    "adjective_mixed": _by_case(
        "Adjective endings after ein / kein / mein …", "Where ein shows no ending (ein Mann, ein Kind), the adjective shows it: -er, -es.",
        {"nom": ["-er", "-e", "-es", "-en"], "akk": ["-en", "-e", "-es", "-en"],
         "dat": ["-en", "-en", "-en", "-en"], "gen": ["-en", "-en", "-en", "-en"]}),
    "adjective_strong": _by_case(
        "Adjective endings with no article", "With no article, the adjective takes the der/die/das ending itself (dem → -em).",
        {"nom": ["-er", "-e", "-es", "-e"], "akk": ["-en", "-e", "-es", "-e"],
         "dat": ["-em", "-er", "-em", "-en"], "gen": ["-en", "-er", "-en", "-er"]}),
    "personal_pronouns": {
        "title": "Personal pronouns", "note": "",
        "cols": [("", "English"), ("nom", "Nominativ"), ("akk", "Akkusativ"), ("dat", "Dativ")],
        "rows": [(None, r) for r in [
            ["I / me", "ich", "mich", "mir"], ["you", "du", "dich", "dir"], ["he / him", "er", "ihn", "ihm"],
            ["she / her", "sie", "sie", "ihr"], ["it", "es", "es", "ihm"], ["we / us", "wir", "uns", "uns"],
            ["you (pl.)", "ihr", "euch", "euch"], ["they / them", "sie", "sie", "ihnen"],
            ["you (formal)", "Sie", "Sie", "Ihnen"]]],
    },
    "preposition_cases": {
        "title": "Which case after a preposition", "note": "Two-way prepositions: Akkusativ for movement to a place (wohin?), Dativ for location (wo?).",
        "cols": [("", "Case"), ("", "Prepositions")],
        "rows": [
            ("akk", ["Akkusativ", "durch, für, gegen, ohne, um, bis"]),
            ("dat", ["Dativ", "aus, bei, mit, nach, seit, von, zu, gegenüber"]),
            ("two", ["Akk or Dat", "an, auf, hinter, in, neben, über, unter, vor, zwischen"]),
            ("gen", ["Genitiv", "wegen, trotz, während, statt"]),
        ],
    },
}


def chart_for(item) -> dict | None:
    """The chart for an item with highlight info: {"title", "note", "cols": [label], "rows": [[cell]], "hl": {(r, c)}}.
    Row/column indexes count the header row/column as 0."""
    spec = CHARTS.get(getattr(item, "chart", "none") or "none")
    if not spec:
        return None
    case, gender = item.chart_case, item.chart_gender
    hl = set()
    col_keys = [k for k, _ in spec["cols"]]
    for r, (rkey, cells) in enumerate(spec["rows"], start=1):
        for c in range(1, len(cells)):
            ckey = col_keys[c]
            if spec is CHARTS["preposition_cases"]:
                # the case row, plus the two-way row when the case is akk/dat (the learner may be on either side)
                if rkey == case or (rkey == "two" and case in ("akk", "dat")):
                    hl.add((r, c))
            elif rkey is None:  # pronouns: highlight the case column
                if ckey == case:
                    hl.add((r, c))
            elif rkey == case and (ckey == gender or not gender):
                hl.add((r, c))
    return {"title": spec["title"], "note": spec["note"], "cols": [lbl for _, lbl in spec["cols"]],
            "rows": [cells for _, cells in spec["rows"]], "hl": hl}
