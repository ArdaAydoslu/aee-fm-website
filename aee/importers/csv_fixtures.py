import csv
import io

from .base import FixtureImporter, ImportFormatError, register

MAX_ROWS = 2000
ALIASES = {"date": "match_date", "match_date": "match_date", "competition": "competition", "home": "home", "home_team": "home",
           "away": "away", "away_team": "away", "home_score": "home_score", "away_score": "away_score",
           "status": "status", "round": "round_label", "matchday": "round_label"}


@register
class CsvFixtureImporter(FixtureImporter):
    key = "csv"
    label = "CSV (date, competition, home, away, home_score, away_score, status, round)"

    def parse(self, raw):
        if len(raw) > 1_000_000:
            raise ImportFormatError("File is too large (max 1 MB).")
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise ImportFormatError("File must be UTF-8 encoded CSV. In Excel use 'Save as CSV UTF-8'.")
        sample = text[:2048]
        delim = ";" if sample.count(";") > sample.count(",") else ","
        reader = csv.DictReader(io.StringIO(text), delimiter=delim)
        if not reader.fieldnames:
            raise ImportFormatError("The file is empty.")
        mapping = {h: ALIASES.get((h or "").strip().lower().replace(" ", "_")) for h in reader.fieldnames}
        present = set(mapping.values())
        missing = {"match_date", "competition", "home", "away"} - present
        if missing:
            raise ImportFormatError("Missing required column(s): " + ", ".join(sorted(missing)))
        rows = []
        for i, rec in enumerate(reader, start=2):
            if i - 1 > MAX_ROWS:
                raise ImportFormatError(f"Too many rows (max {MAX_ROWS}).")
            data = {mapping[k]: (v or "").strip() for k, v in rec.items() if mapping.get(k)}
            if not any(data.values()):
                continue
            has_score = data.get("home_score") or data.get("away_score")
            data["status"] = data.get("status") or ("played" if has_score else "scheduled")
            rows.append((i, data))
        if not rows:
            raise ImportFormatError("No data rows found.")
        return rows
