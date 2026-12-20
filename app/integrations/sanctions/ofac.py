"""OFAC Specially Designated Nationals (SDN) list adapter (U.S. Treasury, public domain).

Files: SDN.CSV (primary records) and ALT.CSV (aliases) from the OFAC Sanctions
List Service.  The CSVs have no header row and use '-0-' for empty fields.
"""
from __future__ import annotations

import csv
import hashlib
import io

from ..base import HttpClient, InvalidResponse

BASE = "https://sanctionslistservice.ofac.treas.gov/api/PublicationPreview/exports/"


def _v(x: str) -> str | None:
    x = (x or "").strip().strip("\x1a")
    return None if x in ("-0-", "") else x


class OfacSdnProvider:
    key = "ofac_sdn"

    def __init__(self, client: HttpClient):
        self.client = client

    def fetch(self) -> dict:
        sdn_text, _ = self.client.request(BASE + "SDN.CSV", provider=self.key, timeout=60)
        alt_text, _ = self.client.request(BASE + "ALT.CSV", provider=self.key, timeout=60)
        version = hashlib.sha256((sdn_text + alt_text).encode("utf-8", "ignore")).hexdigest()[:16]
        aliases: dict = {}
        for r in csv.reader(io.StringIO(alt_text)):
            if len(r) >= 4 and _v(r[0]) and _v(r[3]):
                aliases.setdefault(r[0].strip(), []).append(_v(r[3]))
        entries = []
        for r in csv.reader(io.StringIO(sdn_text)):
            if len(r) < 4 or not _v(r[0]) or not _v(r[1]):
                continue
            uid = r[0].strip()
            entries.append({
                "uid": uid, "name": _v(r[1]), "entry_type": (_v(r[2]) or "entity").lower(),
                "programs": _v(r[3]), "remarks": _v(r[11]) if len(r) > 11 else None,
                "aliases": aliases.get(uid, []),
            })
        if len(entries) < 1000:
            raise InvalidResponse(f"SDN list unexpectedly small ({len(entries)} records)", self.key)
        return {"entries": entries, "version": version, "alias_count": sum(len(v) for v in aliases.values())}

    def health_check(self) -> str:
        text, _ = self.client.request(BASE + "SDN.CSV", provider=self.key, timeout=60)
        return f"OK - SDN file reachable ({len(text.splitlines()):,} lines)"
