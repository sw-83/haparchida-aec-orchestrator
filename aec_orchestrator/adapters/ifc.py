# SPDX-License-Identifier: Apache-2.0
"""ifc-json adapter: one file card per `00_manifest.json` (model, storeys, spaces).

A project can hold several models (architecture and the consultants' models): each model has its
own folder `ifc_out/<model>/` with its own `00_manifest.json`. A manifest directly in `ifc_out/`
is read as well.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Iterator

from ..contract import card_check
from ..monitor.collect import read_json
from ..project_profile import load_project_profile
from . import claim, file_time, make_card, pointer

SCHEMA = "ifc.manifest/1"
_SHA_RE = re.compile(r"^[0-9a-f]{64}$")
# A room number: "1.04", "0.12a", "B-101", "203", "BT1-EG-01", "H01.02.03", "ARC-101"
# (no whitespace; must contain at least one digit so plain words like "Besprechung" never match).
ROOM_NUMBER_RE = re.compile(r"[A-Za-z0-9]{1,6}(?:[.\-/][A-Za-z0-9]{1,6})*")
AREA_KEYS = (
    ("Qto_SpaceBaseQuantities", "NetFloorArea"),
    ("BaseQuantities", "NetFloorArea"),
    ("Qto_SpaceBaseQuantities", "GrossFloorArea"),
    ("BaseQuantities", "GrossFloorArea"),
)
_SI_LINEAR_PREFIX = {"MILLI": 1e-3, "CENTI": 1e-2, "DECI": 1e-1, "KILO": 1e3}
_IMPERIAL_AREA_TO_M2 = {
    "SQUARE_FOOT": 0.09290304,
    "SQUARE_FEET": 0.09290304,
    "FOOT": 0.09290304,
    "SQUARE_INCH": 0.00064516,
    "INCH": 0.00064516,
}
_MEP_DISCIPLINES = {"mep", "mechanical", "electrical", "plumbing"}
_MEP_PSET_TOKENS = ("thermal", "hvac", "airflow", "energy", "mechanical", "electrical", "plumbing", "flow", "lighting")


def _is_room_number(value: str) -> bool:
    return bool(value and any(ch.isdigit() for ch in value) and ROOM_NUMBER_RE.fullmatch(value))


def _text(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def _authoring_app_text(app: Any) -> str:
    if isinstance(app, dict):
        name = _text(app.get("name") or app.get("application_full_name") or app.get("identifier"))
        version = _text(app.get("version"))
        if name and version and version not in name:
            return f"{name} {version}"
        return name or version
    return _text(app)


def _walk(
    nodes: list[Any],
    path: tuple = ("spatial_tree",),
    storey: tuple | None = None,
    building: str | None = None,
) -> Iterator[tuple[dict, tuple, tuple | None, str | None]]:
    for i, node in enumerate(nodes or []):
        if not isinstance(node, dict):
            continue
        here = (*path, i)
        cur_building = building
        if node.get("ifc_class") in {"IfcBuilding", "IfcFacility", "IfcBridge", "IfcRoad", "IfcRailway", "IfcMarineFacility"}:
            cur_building = _text(node.get("name")) or _text(node.get("global_id")) or building
        yield node, here, storey, cur_building
        child_storey = (node, here) if node.get("ifc_class") == "IfcBuildingStorey" else storey
        yield from _walk(node.get("children") or [], (*here, "children"), child_storey, cur_building)


def _area_to_m2_scale(manifest: dict[str, Any]) -> float | None:
    units = manifest.get("units") or {}
    explicit = units.get("area_to_m2_scale")
    if isinstance(explicit, (int, float)) and not isinstance(explicit, bool) and explicit > 0:
        return float(explicit)
    for unit in units.get("declared_units") or []:
        if not isinstance(unit, dict) or unit.get("unittype") != "AREAUNIT":
            continue
        name = _text(unit.get("name")).upper()
        prefix = _text(unit.get("prefix")).upper()
        if name == "SQUARE_METRE":
            lin = _SI_LINEAR_PREFIX.get(prefix, 1.0) if prefix else 1.0
            return lin * lin
        if name in _IMPERIAL_AREA_TO_M2:
            return _IMPERIAL_AREA_TO_M2[name]
    return None


def _compact_spaces(folder: Path, source_name: str) -> dict[str, dict[str, Any]]:
    for path in sorted(folder.glob("*.compact.json")):
        data = read_json(path, ("haparchida-ifc-compact", "ifc.compact/"))
        if not isinstance(data, dict):
            continue
        if source_name and Path(_text(data.get("source_file")).replace("\\", "/")).name not in {"", source_name}:
            continue
        return {
            e["global_id"]: e
            for e in data.get("elements") or []
            if isinstance(e, dict) and e.get("ifc_class") == "IfcSpace" and e.get("global_id")
        }
    return {}


def _slot_with_si(value: Any) -> tuple[Any, bool]:
    if isinstance(value, dict):
        if "si_value" in value and value.get("si_value") is not None:
            return value.get("si_value"), True
        return value.get("value"), False
    return value, False


def _slot(value: Any) -> Any:
    raw, _is_si = _slot_with_si(value)
    return raw


def _basis(name: str) -> str | None:
    low = name.lower()
    if "planned" in low:
        if "net" in low:
            return "net_planned_area"
        if "gross" in low:
            return "gross_planned_area"
    if "net" in low:
        return "net_floor_area"
    if "gross" in low:
        return "gross_floor_area"
    return None


def _space_role(element: dict[str, Any], attrs: dict[str, Any], model_discipline: str | None) -> str:
    if model_discipline in _MEP_DISCIPLINES:
        return "mep_space"
    # compact JSON has both as fields of the element; the spatial tree of the manifest has them in `attributes`
    obj_type = " ".join(_text(v) for v in (element.get("object_type") or attrs.get("ObjectType"),
                                           element.get("predefined_type") or attrs.get("PredefinedType"))).lower()
    if any(tok in obj_type for tok in ("mep", "hvac", "plenum", "mechanical", "electrical", "analytical")):
        return "mep_space"
    properties = element.get("properties") or {}
    for pset_name in properties:
        # sets of the IFC standard such as Pset_SpaceThermalRequirements also belong to ordinary rooms
        low = str(pset_name).lower()
        if not str(pset_name).startswith("Pset_") and any(tok in low for tok in _MEP_PSET_TOKENS):
            return "mep_space"
    return "architectural_room"


def _area(element: dict[str, Any], area_scale: float | None) -> tuple[float | None, str | None, str, str | None]:
    """Room area in this order (first hit wins): base quantities, the standard Pset_SpaceCommon,
    other area quantities (e.g. `GSA BIM Area`), then an `Area` property of an authoring-tool property set.

    Returns (value_m2, "quantities.<set>.<name>" or "properties.<set>.<name>", confidence, area_basis).
    """
    def _conv(raw_slot: Any) -> float | None:
        raw_val, is_si = _slot_with_si(raw_slot)
        number = card_check.parse_number(raw_val)
        if number is None:
            return None
        if is_si:
            return number
        if area_scale is None or (isinstance(raw_slot, dict) and raw_slot.get("unit")):
            return None  # the value has a unit of its own that could not be converted
        return number * area_scale

    quantities = element.get("quantities") or {}
    properties = element.get("properties") or {}
    for qset, name in AREA_KEYS:
        group = quantities.get(qset)
        number = _conv(group.get(name)) if isinstance(group, dict) else None
        if number is not None:
            return number, f"quantities.{qset}.{name}", "high", _basis(name)
    common = properties.get("Pset_SpaceCommon")
    for name in ("NetPlannedArea", "GrossPlannedArea"):
        number = _conv(common.get(name)) if isinstance(common, dict) else None
        if number is not None:
            return number, f"properties.Pset_SpaceCommon.{name}", "medium", _basis(name)
    base = {q for q, _n in AREA_KEYS}
    for qset in sorted(k for k in quantities if k not in base and isinstance(quantities[k], dict)):
        for name in sorted(quantities[qset]):
            slot = quantities[qset][name]
            kind = slot.get("ifc_quantity_type") if isinstance(slot, dict) else None
            if "area" not in name.lower() or (kind and kind != "IfcQuantityArea"):
                continue
            number = _conv(slot)
            if number is not None:
                return number, f"quantities.{qset}.{name}", "medium", _basis(name)
    for pset in sorted(k for k in properties if k != "Pset_SpaceCommon" and isinstance(properties[k], dict)):
        for name in sorted(properties[pset]):
            if name.strip().lower() != "area":
                continue
            number = _conv(properties[pset][name])
            if number is not None:
                return number, f"properties.{pset}.{name}", "medium", None
    return None, None, "", None


def _number_property(element: dict[str, Any]) -> tuple[str, str] | None:
    """A room number from Pset_SpaceCommon.Reference, else from a `Number` property of another property set."""
    properties = element.get("properties") or {}
    common = properties.get("Pset_SpaceCommon")
    candidates = [("Pset_SpaceCommon", "Reference")] if isinstance(common, dict) else []
    candidates += [(p, n) for p in sorted(properties) if p != "Pset_SpaceCommon" and isinstance(properties[p], dict)
                   for n in sorted(properties[p]) if n.strip().lower() == "number"]
    for pset, name in candidates:
        value = _text(_slot((properties.get(pset) or {}).get(name)))
        if _is_room_number(value):
            return value, f"{pset}.{name}"
    return None


def manifest_paths(ws: Any) -> list[Path]:
    """`ifc_out/00_manifest.json` and `ifc_out/<model>/00_manifest.json` (one folder per model)."""
    root = ws.path(ws.output_rel("ifc", "ifc_out"))
    if not root.is_dir():
        return []
    paths = [root / "00_manifest.json"] + sorted(p / "00_manifest.json" for p in root.iterdir() if p.is_dir())
    return [p for p in paths if p.is_file()]


def _discipline(
    filename: str,
    folder_name: str,
    *,
    role_table: str = "generic",
    role_overrides: dict[str, str] | None = None,
    custom_regex: str | None = None,
) -> tuple[str, str, str] | None:
    """(discipline, raw, method) from the ISO 19650 role code of the file name, else from words in the names."""
    cid, _rev = card_check.container_from_filename(filename)
    iso = card_check.parse_iso19650(cid, custom_regex=custom_regex)
    if iso and iso.get("role"):
        value = card_check.discipline_from_role(iso["role"], table=role_table, overrides=role_overrides)
        if value:
            return value, iso["role"], "source.filename.role"
    for raw, method in ((Path(filename).stem, "source.filename"), (folder_name, "folder")):
        value, alias = card_check.match_phrase("discipline", re.sub(r"[_\-.]+", " ", raw))
        if value:
            return value, alias or raw, method
    return None


def _georef_claims(manifest: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract canonical georeferencing claims (`geo.*`) from `manifest['georeferencing']`."""
    geo = manifest.get("georeferencing")
    if not isinstance(geo, dict):
        return []
    out: list[dict[str, Any]] = []
    units = manifest.get("units") or {}
    len_scale = units.get("length_to_meter_scale")
    len_scale = float(len_scale) if isinstance(len_scale, (int, float)) and not isinstance(len_scale, bool) and len_scale > 0 else 1.0

    crs_list = [c for c in (geo.get("projected_crs") or []) if isinstance(c, dict)]
    mc_list = [m for m in (geo.get("map_conversions") or []) if isinstance(m, dict)]
    sites = [s for s in (geo.get("sites") or []) if isinstance(s, dict)]

    if crs_list:
        crs0 = crs_list[0]
        crs_name = _text(crs0.get("Name"))
        if crs_name:
            out.append(claim("geo.crs_epsg", crs_name, crs_name, method="adapter.ifc:georeferencing.projected_crs",
                             evidence=pointer("georeferencing", "projected_crs", 0, "Name"), confidence="exact"))
        vdatum = _text(crs0.get("VerticalDatum"))
        if vdatum:
            out.append(claim("geo.vertical_datum", vdatum, vdatum, method="adapter.ifc:georeferencing.projected_crs",
                             evidence=pointer("georeferencing", "projected_crs", 0, "VerticalDatum"), confidence="exact"))

    if mc_list:
        mc0 = mc_list[0]
        # IFC stores these in the MapUnit of the target CRS (else the project length unit): convert to metres
        map_scale = mc0.get("map_unit_scale")
        if isinstance(map_scale, (int, float)) and not isinstance(map_scale, bool) and map_scale > 0:
            map_scale, map_conf = float(map_scale), "exact"
        else:
            map_scale, map_conf = len_scale, "medium"  # older manifest without map_unit_scale
        unreadable = mc0.get("map_unit_source") == "unreadable"  # a MapUnit nobody can convert: no metre claims
        for src_k, dst_k in () if unreadable else (("Eastings", "geo.eastings"), ("Northings", "geo.northings"), ("OrthogonalHeight", "geo.orthogonal_height_m")):
            val = mc0.get(src_k)
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                out.append(claim(dst_k, card_check.round_si(float(val) * map_scale), val, unit="m",
                                 method=f"adapter.ifc:georeferencing.map_conversions.{src_k}",
                                 evidence=pointer("georeferencing", "map_conversions", 0, src_k), confidence=map_conf))
        out.append(claim("geo.lo_georef", "LoGeoRef50", "IfcMapConversion",
                         method="adapter.ifc:georeferencing.lo_georef",
                         evidence=pointer("georeferencing", "map_conversions", 0), confidence="high", origin="derived"))
    elif sites:
        s0 = sites[0]
        lat = s0.get("ref_latitude")
        lon = s0.get("ref_longitude")
        elev = s0.get("ref_elevation")
        if isinstance(lat, list) and len(lat) >= 3:
            lat_s = f"{lat[0]}d{lat[1]}m{lat[2]}s"
            out.append(claim("geo.ref_latitude", lat_s, lat, method="adapter.ifc:georeferencing.sites.ref_latitude",
                             evidence=pointer("georeferencing", "sites", 0, "ref_latitude"), confidence="high"))
        if isinstance(lon, list) and len(lon) >= 3:
            lon_s = f"{lon[0]}d{lon[1]}m{lon[2]}s"
            out.append(claim("geo.ref_longitude", lon_s, lon, method="adapter.ifc:georeferencing.sites.ref_longitude",
                             evidence=pointer("georeferencing", "sites", 0, "ref_longitude"), confidence="high"))
        if isinstance(elev, (int, float)) and not isinstance(elev, bool):
            out.append(claim("geo.ref_elevation_m", card_check.round_si(float(elev) * len_scale), elev, unit="m",
                             method="adapter.ifc:georeferencing.sites.ref_elevation",
                             evidence=pointer("georeferencing", "sites", 0, "ref_elevation"), confidence="high"))
        if isinstance(lat, list) and isinstance(lon, list):
            out.append(claim("geo.lo_georef", "LoGeoRef20", "IfcSite.RefLatitude",
                             method="adapter.ifc:georeferencing.lo_georef",
                             evidence=pointer("georeferencing", "sites", 0), confidence="medium", origin="derived"))
    return out


def build(ws: Any) -> list[tuple[dict[str, Any], str]]:
    out: list[tuple[dict[str, Any], str]] = []
    for path in manifest_paths(ws):
        card = _model_card(ws, path)
        if card is not None:
            out.append((card, ws.rel(path)))
    return out


def _model_card(ws: Any, path: Path) -> dict[str, Any] | None:
    folder = path.parent
    manifest = read_json(path, ("haparchida-ifc-manifest", "ifc.manifest/"))
    if not isinstance(manifest, dict):
        return None
    source = manifest.get("source") or {}
    filename = Path(_text(source.get("filename")).replace("\\", "/")).name or "model.ifc"
    sha = _text(source.get("sha256")).lower()

    doc_claims = []
    cid, _rev = card_check.container_from_filename(filename)
    if card_check.parse_iso19650(cid):
        doc_claims.append(claim("container_id", card_check.container_key(cid), filename, method="adapter.ifc:source.filename",
                                evidence=pointer("source", "filename"), confidence="medium", origin="derived"))
    if _text(source.get("schema")):
        doc_claims.append(claim("model.ifc_schema", _text(source["schema"]), source.get("schema"),
                                method="adapter.ifc:source.schema", evidence=pointer("source", "schema"), confidence="exact"))
    apps = [_authoring_app_text(a) for a in source.get("authoring_applications") or [] if _authoring_app_text(a)]
    app = apps[0] if apps else _text(source.get("originating_system"))
    if app:
        doc_claims.append(claim("model.authoring_app", app, app, method="adapter.ifc:source.authoring_app",
                                evidence=pointer("source", "authoring_applications" if apps else "originating_system"),
                                confidence="high"))
    authored, _q = card_check.normalize_timestamp(source.get("time_stamp"))
    if authored:
        doc_claims.append(claim("model.authored_at", authored, source.get("time_stamp"), method="adapter.ifc:source.time_stamp",
                                evidence=pointer("source", "time_stamp"), confidence="high"))

    profile = load_project_profile(getattr(ws, "root", None))
    discipline = _discipline(
        filename,
        folder.name if folder != ws.path(ws.output_rel("ifc", "ifc_out")) else "",
        role_table=str(profile.get("national_annex") or "generic"),
        role_overrides=profile.get("role_overrides") if isinstance(profile.get("role_overrides"), dict) else None,
        custom_regex=profile.get("container_id_regex"),
    )
    model_discipline = discipline[0] if discipline else None
    if discipline:
        doc_claims.append(claim("discipline", discipline[0], discipline[1], method=f"adapter.ifc:{discipline[2]}",
                                evidence=pointer("source", "filename"), confidence="medium", origin="derived"))
    doc_claims.extend(_georef_claims(manifest))
    walked = list(_walk(manifest.get("spatial_tree") or []))
    infra_facilities = [
        (node, where)
        for node, where, _s, _b in walked
        if node.get("ifc_class") in {"IfcBridge", "IfcRoad", "IfcRailway", "IfcMarineFacility", "IfcFacility"}
    ]
    if infra_facilities:
        f_node, f_where = infra_facilities[0]
        fid = _text(f_node.get("name")) or _text(f_node.get("global_id"))
        if fid:
            doc_claims.append(claim("facility.id", fid, fid, method="adapter.ifc:spatial_tree.facility",
                                    evidence=pointer(*f_where), confidence="exact"))
        doc_claims.append(claim("facility.ifc_class", str(f_node.get("ifc_class")), str(f_node.get("ifc_class")),
                                method="adapter.ifc:spatial_tree.facility_class",
                                evidence=pointer(*f_where, "ifc_class"), confidence="exact"))
    subjects = [{"ref": "doc", "type": "container", "claims": doc_claims}]
    relations = []
    compact = _compact_spaces(folder, filename)
    area_scale = _area_to_m2_scale(manifest)
    distinct_buildings = {b for _n, _w, _s, b in walked if b}
    multi_building = len(distinct_buildings) > 1
    for node, where, storey, building in walked:
        gid = _text(node.get("global_id"))
        if not gid:
            continue
        if node.get("ifc_class") == "IfcBuildingStorey":
            claims = [claim("storey.global_id", gid, gid, method="adapter.ifc:spatial_tree.global_id",
                            evidence=pointer(*where, "global_id"), confidence="exact")]
            if multi_building and building:
                claims.append(claim("building.id", building, building, method="adapter.ifc:spatial_tree.building",
                                    evidence=pointer(*where), confidence="exact"))
            if _text(node.get("name")):
                claims.append(claim("storey.name", _text(node["name"]), node.get("name"), method="adapter.ifc:spatial_tree.name",
                                    evidence=pointer(*where, "name"), confidence="high"))
            long_name = _text((node.get("attributes") or {}).get("LongName") or node.get("long_name"))
            if long_name:
                claims.append(claim("storey.long_name", long_name, long_name, method="adapter.ifc:spatial_tree.long_name",
                                    evidence=pointer(*where, "attributes", "LongName"), confidence="high"))
            elevation = node.get("elevation_m")
            if isinstance(elevation, (int, float)) and not isinstance(elevation, bool):
                claims.append(claim("storey.elevation_m", card_check.round_si(float(elevation)), elevation, unit="m",
                                    method="adapter.ifc:spatial_tree.elevation_m", evidence=pointer(*where, "elevation_m"),
                                    confidence="high"))
            subjects.append({"ref": f"storey:{gid}", "type": "storey", "claims": claims})
        elif node.get("ifc_class") == "IfcSpace":
            element = compact.get(gid, {})
            attrs = element.get("attributes") or node.get("attributes") or {}
            claims = [claim("space.global_id", gid, gid, method="adapter.ifc:spatial_tree.global_id",
                            evidence=pointer(*where, "global_id"), confidence="exact")]
            if multi_building and building:
                claims.append(claim("building.id", building, building, method="adapter.ifc:spatial_tree.building",
                                    evidence=pointer(*where), confidence="exact"))
            role = _space_role(element, attrs, model_discipline)
            claims.append(claim("space.role", role, element.get("object_type") or attrs.get("ObjectType") or model_discipline or role,
                                method="adapter.ifc:space.role", evidence=pointer(*where), confidence="medium", origin="derived"))
            name = _text(node.get("name"))
            long_name = _text(attrs.get("LongName") or node.get("long_name"))
            if _is_room_number(name):
                claims.append(claim("space.number", name, node.get("name"), method="adapter.ifc:space.name",
                                    evidence=pointer(*where, "name"), confidence="high"))
            else:
                if name and not long_name:
                    long_name = name  # IfcSpace.Name holds a room name, not a number
                number = _number_property(element)
                if number:
                    claims.append(claim("space.number", number[0], number[0], method=f"adapter.ifc:properties.{number[1]}",
                                        evidence="compact:/elements", confidence="medium"))
            if long_name:
                claims.append(claim("space.name", long_name, long_name, method="adapter.ifc:space.long_name",
                                    evidence=pointer(*where, "attributes", "LongName"), confidence="high"))
            area, qname, confidence, basis = _area(element, area_scale)
            if area is not None:
                claims.append(claim("space.area_m2", card_check.round_si(area), area, unit="m2",
                                    method=f"adapter.ifc:{qname}", evidence="compact:/elements",
                                    confidence=confidence, qualifiers={"area_basis": basis} if basis else None))
            subjects.append({"ref": f"space:{gid}", "type": "space", "claims": claims})
            if storey is not None and _text(storey[0].get("global_id")):
                relations.append({"from": f"space:{gid}", "rel": "in_storey", "to": f"storey:{storey[0]['global_id']}"})

    return make_card(
        schema=SCHEMA,
        generated_at=file_time(path),
        kind="file",
        filename=filename,
        sha256=sha if _SHA_RE.match(sha) else card_check.sha256_file(path),
        size_bytes=source.get("size_bytes") if isinstance(source.get("size_bytes"), int) else None,
        media_type="application/x-step",
        native_path=ws.rel(path),
        subjects=subjects,
        relations=relations,
        warnings=[] if _SHA_RE.match(sha) else ["source sha256 missing; fallback hash used (not eligible for T1 hash linking)"],
    )
