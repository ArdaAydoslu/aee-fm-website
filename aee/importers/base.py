"""Modular import layer.

An importer turns an uploaded file into plain rows (dicts with the keys used by
services.fixtures.validate_fixture). Every importer then goes through the same
validation and de-duplication, so a future Football Manager adapter only has to
implement `parse`. Register it with @register and set the provenance to 'fm_export'.
"""
from dataclasses import dataclass, field

from ..services.common import ValidationError
from ..services.fixtures import insert_fixture, validate_fixture

REGISTRY = {}


class ImportFormatError(ValueError):
    pass


def register(cls):
    REGISTRY[cls.key] = cls()
    return cls


class FixtureImporter:
    key = ""
    label = ""

    def parse(self, raw: bytes):  # -> list[(line_number, dict)]
        raise NotImplementedError


@dataclass
class ImportResult:
    created: int = 0
    skipped: int = 0
    errors: list = field(default_factory=list)


def import_fixtures(db, importer_key, raw, season_id, source, actor_id):
    importer = REGISTRY.get(importer_key)
    if importer is None:
        raise ImportFormatError("Unknown import format.")
    rows = importer.parse(raw)
    result = ImportResult()
    cleaned, seen = [], set()
    for line, data in rows:
        data["source"] = source
        try:
            c = validate_fixture(db, season_id, data)
        except ValidationError as e:
            result.errors.append(f"Row {line}: {e}")
            continue
        key = (c["competition_id"], c["home_club_id"], c["away_club_id"], c["match_date"])
        exists = db.execute("SELECT 1 FROM fixtures WHERE season_id=? AND competition_id=? AND home_club_id=? AND away_club_id=? AND match_date=?",
                            (season_id, *key)).fetchone()
        if key in seen or exists:
            result.skipped += 1
            continue
        seen.add(key)
        cleaned.append(c)
    if result.errors:  # all-or-nothing: nothing is written if any row is invalid
        return result
    for c in cleaned:
        insert_fixture(db, c, actor_id)
        result.created += 1
    return result
