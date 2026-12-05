#!/usr/bin/env python3
"""Build the La Linia archive overlay from the audited Drive reconstruction (stdlib only)."""
import argparse
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from hashlib import sha256
import gzip
import json
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Prague")
SHEET = "https://docs.google.com/spreadsheets/d/1LPh6qHEi9pcGv_Cg1D9q0GpL8NsIJStdrpujHEcITlk/edit"
ARCHIVE = "https://drive.google.com/drive/folders/1a7LTaDxGutgMvkqyaABQSR4RgKGroqub"
SCRIPTS = "https://drive.google.com/file/d/11hMuj3YigwUhHGl_rKbESEpX020TgnKS/view"
RULES = "https://podsveti.cz/la_linia/pravidla"
MAP = "https://podsveti.cz/la_linia/api/map"
SOURCE = "https://podsveti.cz/la_linia/api/game_history"
MINUTE = ("total tram train metro area bound decay bonus held tram_held train_held components largest rank").split()
POINTS = ("tram", "train", "metro", "area", "total")
ACTIONS = ("first", "takeover", "reinforce", "train_capture", "metro")
DESCRIPTIONS = {
    "timeline-changes.json": "Minutové změny skóre, držení, spojnic a území",
    "tickets.json": "Chronologické změny jízdenek a denní souhrny",
    "team-metrics.json": "Doplňující týmové statistiky a efektivita jízdenek",
    "final-map.json": "Konečné vlastnictví zastávek a spojnic (bez duplicit geometrie)",
    "train.json": "Vlaková zabrání a uzamčení",
    "validation.json": "Výsledky kontrol a velikosti časových řad",
}
TABS = dict(zip(
    ("teams stations edges captures tram train metro decay territory events daily team-stats "
     "station-stats results duels holding activity leadership").split(),
    [1, 2, 3, 5, 6, 7, 8, 9, 10, 11, 13, 14, 15, 16, 20, 21, 22, 23],
))


def check(ok, message):
    if not ok:
        raise ValueError(message)


def pack(value):
    return (json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n").encode()


def read(path):
    return json.loads(path.read_bytes())


def instant(value):
    return datetime.fromisoformat(value).astimezone(TZ)


def fmt(value):
    return value.isoformat(timespec="seconds")


def seconds(delta):
    return int(delta.total_seconds())


def rate(numerator, denominator):
    return round(numerator / denominator, 8) if denominator else None


def write(path, value):
    data = pack(value)
    check(read_json_bytes(data) == value, f"Failed round-trip: {path.name}")
    path.write_bytes(data)


def read_json_bytes(data):
    return json.loads(data)


def build(model_path, matrices_path, map_path, repo, out, live_path):
    model = read(model_path)
    tables = read(matrices_path)["tables"]
    tabs = {int(name[:2]): rows for name, rows in tables.items()}
    old_map = read(map_path)
    data = repo / "data/archive"
    before = sorted(data.glob("timeline-[0-9][0-9][0-9][0-9][0-9].json"))
    legacy = {key: read(data / (key + ".json")) for key in TABS}
    minute_table = tabs[12]
    header, minute_rows = minute_table[0], minute_table[1:]
    names = {t["id"]: t["name"] for t in model["teams"]}
    team_ids = [next(k for k in names if names[k] == name)
                for name in (c.split(" | ")[0] for c in header[3::len(MINUTE)])]
    check(len(team_ids) == len(set(team_ids)) == 5, "Team order invalid")
    keys = list(map(str, team_ids))
    settings = model["settings"]
    start, end = map(instant, (settings["game_start_datetime"], settings["game_end_datetime"]))
    days = (end.date() - start.date()).days
    span = seconds(end - start)
    check(days == 14 and len(minute_rows) == span // 60 + 1 == 20161, "Unexpected game interval")
    check(start.strftime("%H:%M:%S") == end.strftime("%H:%M:%S") == settings["new_day_time"], "Invalid day boundary")
    check(all(len(r) == 3 + len(team_ids) * len(MINUTE) for r in minute_rows), "Invalid minute schema")

    # Published chunks have one header total, not a header in each file.
    missing = []
    if before:
        previous = {}
        for file in before:
            values = read(file)
            if file == before[0]:
                check(values[0] == header, f"Wrong timeline header: {file}")
                values = values[1:]
            for row in values:
                idx = int(row[1])
                check(idx not in previous and 0 <= idx < len(minute_rows), f"Duplicate/out-of-range minute: {idx}")
                check([row[0], *map(int, row[1:])] == minute_rows[idx], f"Minute differs from audited export: {idx}")
                previous[idx] = row
        missing = [idx for idx in range(len(minute_rows)) if idx not in previous]
        check(not missing, "Existing full-minute comparison is incomplete")
    legacy_bytes = sum(p.stat().st_size for p in before)
    # Compare archival tables independently against the workbook inputs where they are used.
    def numeric(v):
        if isinstance(v, str):
            try:
                return int(v)
            except ValueError:
                if "," in v:
                    try:
                        return float(v.replace(",", "."))
                    except ValueError:
                        pass
        return None if v == "" else v
    for name in ("teams", "daily", "results"):
        file_rows = legacy[name]
        ref_rows = tabs[TABS[name]]
        check([list(map(numeric, r)) for r in file_rows] == ref_rows, f"Existing {name} differs from workbook")
    chronology = tabs[11][1:]
    model_events = model["events"]
    refs = {r[0]: r for r in chronology}
    check(len(refs) == len(chronology) == len(model_events) == len(legacy["events"]) - 1, "Chronology count or IDs")
    check([r[0] for r in chronology] == [r[0] for r in legacy["events"][1:]] == [e["id"] for e in model_events],
          "Chronology order changed")
    dates = [instant(e["time"]) for e in model_events]
    check(dates == sorted(dates) and dates[0] >= start and dates[-1] <= end, "Chronology out of bounds")
    station_kind = {s["id"]: s["category"] for s in model["stations"]}
    station_ids = set(station_kind)
    edge_ids = {e["id"] for e in model["edges"]}
    check(len(station_ids) == 398 and len(edge_ids) == 328, "Invalid map topology")
    adjacent = defaultdict(list)
    for edge in model["edges"]:
        a, b = edge["station_a_id"], edge["station_b_id"]
        check(a != b and station_kind[a] == station_kind[b] == "tram", "Invalid tram edge")
        adjacent[a].append(b)
        adjacent[b].append(a)
    for e, time, r in zip(model_events, dates, chronology):
        check((e.get("station_id") in station_ids or e.get("station_id") is None)
              and all(x in names or x is None for x in (e.get("team_id"), e.get("previous_team_id"))),
              f"Invalid event references {e['id']}")
        check(r[1] == time.strftime("%Y-%m-%d %H:%M:%S"), f"Chronology time mismatch {e['id']}")
        for offset, key in enumerate(keys):
            for source, col in (("deltas", 12), ("scores", 37)):
                check([e[source][key][f] for f in POINTS] == r[col+offset*5:col+offset*5+5],
                      f"Chronology scores differ {e['id']}")

    # A patch replaces one entire team vector. Applying all rows with minute <= t yields its state.
    owners, values, last_capture = {}, {}, {}
    edges_owned = Counter()
    tram_held, train_held = Counter(), Counter()
    full_rows, changes, previous_vector = [], [], None
    cursor = 0
    score = model["initial"]
    for i, minute in enumerate(minute_rows):
        now = start + timedelta(minutes=i)
        check(minute[:3] == [now.strftime("%Y-%m-%d %H:%M:%S"), i, 0 if now == end else i // 1440 + 1],
              f"Invalid minute timestamp/day {i}")
        while cursor < len(dates) and dates[cursor] <= now:
            e = model_events[cursor]
            cursor += 1
            score = e["scores"]
            sid, team, kind = e["station_id"], e["team_id"], e["kind"]
            if kind in ("tram_capture", "train_capture"):
                prior = owners.get(sid)
                check(prior == e["previous_team_id"], f"Inconsistent ownership {e['id']}")
                if prior != team:
                    held = tram_held if kind == "tram_capture" else train_held
                    held[team] += 1
                    if prior:
                        held[prior] -= 1
                    if kind == "tram_capture":
                        for neighbor in adjacent[sid]:
                            owner = owners.get(neighbor)
                            if owner == prior and prior is not None:
                                edges_owned[prior] -= 1
                            if owner == team:
                                edges_owned[team] += 1
                owners[sid], values[sid], last_capture[sid] = team, e["after_value"], e["id"]
            elif kind == "decay":
                values[sid] = e["after_value"]
        state = [[score[k][f] for f in MINUTE] + [edges_owned[t]] for t, k in zip(team_ids, keys)]
        check([v for s in state for v in s[:-1]] == minute[3:], f"Minute differs from chronological replay at {i}")
        check(all((s[9], s[10]) == (tram_held[t], train_held[t]) for s, t in zip(state, team_ids)),
              f"Minute holding mismatch {i}")
        # Independently recompute the edge count from the graph.
        recount = Counter(owners[e["station_a_id"]] for e in model["edges"]
                          if owners.get(e["station_a_id"]) is not None
                          and owners.get(e["station_a_id"]) == owners.get(e["station_b_id"]))
        check(recount == edges_owned, f"Edge replay differs {i}")
        patch = [[team, *v] for j, (team, v) in enumerate(zip(team_ids, state))
                 if previous_vector is None or v != previous_vector[j]]
        if patch or now == end:
            changes.append([i, patch])
        full_rows.append([i, state])
        previous_vector = state
    check(cursor == len(dates), "Chronology tail not consumed")
    timeline = dict(start=fmt(start), end=fmt(end), resolution_seconds=60, team_ids=team_ids,
                    fields=MINUTE + ["edges"], rows=changes)
    # Decode the actual serialized payload. Compare every field at each of the 20,161 ticks.
    payload = read_json_bytes(pack(timeline))
    decoded = {}
    ix = 0
    for minute, expected in full_rows:
        if ix < len(payload["rows"]) and payload["rows"][ix][0] == minute:
            for team, *vector in payload["rows"][ix][1]:
                decoded[team] = vector
            ix += 1
        check([decoded[t] for t in team_ids] == expected, f"Compression not lossless at {minute}")
    check(ix == len(changes) and changes[0][0] == 0 and changes[-1][0] == len(full_rows)-1, "Missing timeline endpoints")
    check(all(type(v) is int for _, patch in changes for vector in patch for v in vector), "Noninteger timeline field")

    # Map comparison; unclaimed assets use null, not a fictional owner or player count.
    colors = {t["color"]: t["id"] for t in old_map["teams"]}
    stations = []
    for s in sorted(old_map["stations"], key=lambda s: s["id"]):
        sid = s["id"]
        team = owners.get(sid)
        check(colors.get(s["color"]) == team, f"Final owner mismatch at {sid}")
        if team:
            check(s["value"] == values[sid], f"Final value mismatch at {sid}")
        stations.append([sid, team, values.get(sid), last_capture.get(sid)])
    check({s[0] for s in stations} == station_ids and len(stations) == len(station_ids), "Incomplete final map")
    edges = [[e["id"], (owners.get(e["station_a_id"])
                       if owners.get(e["station_a_id"]) == owners.get(e["station_b_id"]) else None)]
             for e in sorted(model["edges"], key=lambda e: e["id"])]
    def shape(coordinates):
        return min(tuple(map(tuple, coordinates)), tuple(map(tuple, reversed(coordinates))))
    map_edges = {shape(e["coordinates"]): colors.get(e["color"]) for e in old_map["edges"]}
    owner_by_edge = dict(edges)
    check(len(map_edges) == len(edges) and all(map_edges.get(shape(e["coordinates"]), -1) == owner_by_edge[e["id"]]
          for e in model["edges"]), "Final edge owners differ from official map")
    final_map = dict(time=fmt(end), station_fields=["station_id", "team_id", "value", "capture_id"],
                     stations=stations, edge_fields=["edge_id", "team_id"], edges=edges)

    cap_costs = {r[0]: r[17] for r in tabs[6][1:]}
    daily_ref = {(r[0], r[2]): r for r in tabs[13][1:]}
    by_team_ref = {r[0]: r for r in tabs[14][1:]}
    check(len(daily_ref) == days * len(team_ids), "Missing team-day")
    allocated = settings["daily_tickets"]
    daily = []
    ticket_rows = []
    cumulative, usage, expired = Counter(), Counter(), Counter()
    action_totals = defaultdict(Counter)
    exhausted = {}
    day_action = defaultdict(Counter)
    active_day = 0

    def close_day(day):
        for t in team_ids:
            used = usage[t]
            ref = daily_ref[(day, t)]
            check([used, allocated-used] == ref[10:12], f"Team-day tickets mismatch {t}/{day}")
            a = dict((k, day_action[t][k]) for k in ACTIONS)
            check(sum(a.values()) == used, f"Wrong action tally {t}/{day}")
            daily.append(dict(game_day=day, team_id=t, allocated=allocated, spent=used, unused=allocated-used,
                              cumulative_spent=cumulative[t], utilization=rate(used, allocated),
                              spent_by_action=a, exhausted_at=exhausted.get(t)))

    def advance(day):
        nonlocal active_day
        if active_day:
            close_day(active_day)
        active_day = day
        patches = []
        for t in team_ids:
            dropped = allocated - usage[t] if day > 1 else 0
            expired[t] += dropped
            patches.append([t, allocated, allocated, 0, cumulative[t], dropped])
        usage.clear()
        day_action.clear()
        exhausted.clear()
        moment = start + timedelta(days=day-1)
        ticket_rows.append([fmt(moment), "allocation", None, day, patches])

    for e, time in zip(model_events, dates):
        while active_day < days and time >= start + timedelta(days=active_day):
            advance(active_day+1)
        if e["kind"] != "tram_capture":
            continue
        t, value = e["team_id"], e["after_value"]
        check(time < end and value == cap_costs[e["id"]] and type(value) is int and value > 0,
              f"Ticket charge mismatch {e['id']}")
        action = {"first": "first", "takeover": "takeover", "refresh": "reinforce"}[e["capture_type"]]
        usage[t] += value
        cumulative[t] += value
        day_action[t][action] += value
        action_totals[t][action] += value
        check(usage[t] <= allocated and e["game_day"] == active_day, f"Ticket budget/day mismatch {e['id']}")
        if usage[t] == allocated:
            exhausted[t] = fmt(time)
        ticket_rows.append([fmt(time), action, e["id"], active_day,
                            [[t, allocated-usage[t], 0, usage[t], cumulative[t], 0]]])
    close_day(days)
    # End represents game closure, not a fresh allocation or a claim that the balance was observed.
    ticket_rows.append([fmt(end), "closure", None, 0,
                        [[t, 0, 0, usage[t], cumulative[t], allocated-usage[t]] for t in team_ids]])
    ticket_data = dict(time_zone=TZ.key, time_precision="seconds; rule-derived balances",
                       daily_limit=allocated, assumptions={
                       "failed_or_unrecorded_actions": None, "carryover": False,
                       "closure": "No day 15; final unused tickets are closed out analytically."},
                       row_fields=["time", "action", "event_id", "game_day", "teams"],
                       team_fields=["team_id", "available_after", "allocated_now", "spent_today",
                                    "cumulative_spent", "unused_closed_now"],
                       rows=ticket_rows, daily=daily)
    # Replay event balance transitions without relying on daily accumulation internals.
    replay = {t: (0, 0, 0) for t in team_ids}
    for _, action, _, day, entries in read_json_bytes(pack(ticket_data))["rows"]:
        for t, available, granted, spent, total, unused in entries:
            prev_available, prev_spent, prev_total = replay[t]
            charge = total - prev_total
            check(available == prev_available + granted - charge - unused >= 0, "Ticket conservation")
            check(spent == (0 if action == "allocation" else prev_spent + charge), "Ticket daily accumulation")
            replay[t] = (available, spent, total)
    for t in team_ids:
        check(replay[t][0] == 0 and replay[t][2] == by_team_ref[t][8], "Ticket final mismatch")
    check(sum(cumulative.values()) == sum(r["spent"] for r in daily), "Ticket total mismatch")

    # Event-sequence analysis: durations use wall-clock time, not minute sampling.
    team_stat = []
    duration_base = [start, *dates, end]
    duration_scores = [model["initial"], *(e["scores"] for e in model_events)]
    for t, key in zip(team_ids, keys):
        ref = by_team_ref[t]
        rank_time = Counter()
        sole = shared = 0
        lead = lag = None
        for seq, (a, b, scores) in enumerate(zip(duration_base, duration_base[1:], duration_scores)):
            dt = seconds(b-a)
            rank = scores[key]["rank"]
            rank_time[rank] += dt
            if rank == 1:
                if sum(q["rank"] == 1 for q in scores.values()) == 1:
                    sole += dt
                else:
                    shared += dt
            margin = scores[key]["total"] - max(q["total"] for k, q in scores.items() if k != key)
            marker = {"points": abs(margin), "time": fmt(a),
                      "event_id": model_events[seq-1]["id"] if seq else None}
            if margin > 0 and (lead is None or margin > lead["points"]):
                lead = marker
            if margin < 0 and (lag is None or -margin > lag["points"]):
                lag = marker
        check([rank_time[i] for i in range(1,6)] == ref[18:23] and sum(rank_time.values()) == span,
              f"Rank-time mismatch {t}")
        actions = {action: dict(count=0, spent=0, gross_positive=0, gross_loss=0, action_net=0)
                   for action in ACTIONS}
        total_gains = total_losses = 0
        decays = trains_lost = metro_points = 0
        peak = 0
        for e in model_events:
            peak = max(peak, e["scores"][key]["total"])
            delta = e["deltas"][key]
            gains = sum(max(0, delta[k]) for k in POINTS[:-1])
            losses = sum(max(0, -delta[k]) for k in POINTS[:-1])
            check(gains-losses == delta["total"], "Component totals inconsistent")
            total_gains += gains
            total_losses += losses
            kind = e["kind"]
            if kind == "metro":
                metro_points += delta["metro"]
            if e.get("previous_team_id") == t and e.get("team_id") != t and kind == "train_capture":
                trains_lost += 1
            if e["team_id"] != t and kind != "metro":
                continue
            if kind == "decay":
                decays += 1
                continue
            action = ("reinforce" if e["capture_type"] == "refresh" else e["capture_type"]) if kind == "tram_capture" else kind
            if action not in actions:
                continue
            stats = actions[action]
            stats["count"] += 1
            stats["spent"] += e["after_value"] if kind == "tram_capture" else 0
            stats["gross_positive"] += gains
            stats["gross_loss"] += losses
            stats["action_net"] += delta["total"]
        f = model["final"][key]
        reconstructed, official = f["reconstructed"], f["official"]
        check(peak == ref[12] and total_gains-total_losses == reconstructed["total"] and metro_points == reconstructed["metro"],
              f"Team stats disagree {t}")
        for a in actions.values():
            a["gross_points_per_ticket"] = rate(a["gross_positive"], a["spent"])
            a["net_points_per_ticket"] = rate(a["action_net"], a["spent"])
            a["actions_per_ticket"] = rate(a["count"], a["spent"])
        spends = cumulative[t]
        raw_charged_gains = sum(actions[k]["gross_positive"] for k in ACTIONS[:3])
        charged_action_net = sum(actions[k]["action_net"] for k in ACTIONS[:3])
        check(sum(actions[k]["spent"] for k in ACTIONS) == spends and
              all(actions[k]["spent"] == action_totals[t][k] for k in ACTIONS), f"Action totals disagree {t}")
        team_stat.append(dict(team_id=t, reconstructed_rank=reconstructed["rank"], max_score=peak,
                              rank_seconds=[rank_time[i] for i in range(1,6)], sole_lead_seconds=sole,
                              joint_lead_seconds=shared, largest_lead=lead, largest_gap_to_lead=lag,
                              decay_count=decays, train_losses=trains_lost, metro_points=metro_points,
                              gross_gains=total_gains, gross_losses=total_losses, net_score_change=total_gains-total_losses,
                              tickets=dict(allocated=allocated*days, spent=spends, unused=allocated*days-spends,
                                           utilization=rate(spends, allocated*days),
                                           charged_action_gross_points_per_ticket=rate(raw_charged_gains, spends),
                                           charged_action_net_points_per_ticket=rate(charged_action_net, spends),
                                           game_net_points_per_ticket=rate(total_gains-total_losses, spends),
                                           first_captures_per_ticket=rate(actions["first"]["count"], spends),
                                           takeovers_per_ticket=rate(actions["takeover"]["count"], spends),
                                           by_action=actions)))
        r = next(r for r in tabs[16][1:] if r[0] == t)
        check(r[2:7] == [official[k] for k in POINTS] and r[7:12] == [reconstructed[k] for k in POINTS],
              "Final results differ from workbook")
        check(full_rows[-1][1][team_ids.index(t)][:len(MINUTE)] == [reconstructed[k] for k in MINUTE],
              "Final minute score mismatch")
        check(sum(r[16] for r in tabs[13][1:] if r[2] == t) == reconstructed["total"],
              "Daily score sum mismatch")

    if live_path:
        live = read(live_path)
        check(live["daily"] == tabs[13] and live["results"] == tabs[16], "Live workbook daily/results differ")
        for r in live["minute_tail"]:
            check(r[1:] == minute_rows[r[1]][1:], "Live workbook minute tail differs")

    train = tabs[7]
    check(len(train)-1 == sum(e["kind"].startswith("train_") for e in model_events), "Incomplete train list")
    check(len(refs) == len(set(refs)) and all(len(r) == len(train[0]) for r in train), "Invalid train structure")
    # Keep pre-existing header/row API and timestamp representation; repair truncated sheet rows.
    def sheet_form(v):
        if type(v) in (float, int):
            return str(v).replace(".", ",")
        return v
    train_compatible = [train[0], *[[sheet_form(v) for v in row] for row in train[1:]]]
    diffs = [{k: model["final"][str(t)]["differences"][k] for k in POINTS} for t in team_ids]
    check([(t, k, v) for t, d in zip(team_ids, diffs) for k, v in d.items() if v] == [(4, "tram", -1), (4, "total", -1)],
          "Unexpected discrepancy in final results")

    all_minutes = pack(dict(timeline, rows=full_rows))
    change_bytes = pack(timeline)
    report = dict(minutes=len(full_rows), minute_metrics_per_team=len(MINUTE)+1, decoded_values=len(full_rows)*len(team_ids)*(len(MINUTE)+1),
                  changes=len(changes), original_chunks=len(before), legacy_minutes_missing=missing,
                  legacy_chunks_bytes=legacy_bytes, full_comparable_bytes=len(all_minutes), compact_bytes=len(change_bytes),
                  full_comparable_gzip_bytes=len(gzip.compress(all_minutes, mtime=0)), compact_gzip_bytes=len(gzip.compress(change_bytes, mtime=0)),
                  saved_bytes=len(all_minutes)-len(change_bytes), saved_fraction=rate(len(all_minutes)-len(change_bytes),len(all_minutes)),
                  events=len(model_events), event_types=dict(Counter(e["kind"] for e in model_events)),
                  ties_in_event_timestamps=len(dates)-len(set(dates)),
                  ticket_rows=len(ticket_rows), ticket_charges=len(cap_costs), ticket_daily_records=len(daily),
                  ticket_exhaustions=sum(r["exhausted_at"] is not None for r in daily), tickets_spent=sum(cumulative.values()),
                  stations=len(stations), edges=len(edges), final_categories_matched=19, final_totals_matched=4,
                  live_sheet_checked=bool(live_path), status="passed",
                  known_discrepancies=[dict(team_id=4, tram_difference=-1, total_difference=-1)],
                  checks=["minute replay and lossless decode (every minute/field)", "chronology and score reconciliation",
                          "ticket conservation, boundaries and daily/total cross-check", "final map owners, values and edges",
                          "final and daily scores and time in ranks", "JSON round-trip"])
    out.mkdir(parents=True, exist_ok=True)
    created = {"timeline-changes.json": timeline, "tickets.json": ticket_data, "team-metrics.json": team_stat,
               "final-map.json": final_map, "train.json": train_compatible, "validation.json": report}
    for name, obj in created.items():
        write(out / name, obj)
    file_entries = {}
    for stem, table in legacy.items():
        name = stem + ".json"
        p = out / name if name in created else data / name
        rows = len(train_compatible)-1 if stem == "train" else len(table)-1
        file_entries[name] = dict(layout="header_then_rows", records=rows, workbook_tab=TABS[stem],
                                  columns=table[0], bytes=p.stat().st_size, sha256=sha256(p.read_bytes()).hexdigest())
    named = {
        "timeline-changes.json": ("minute_team_patches", len(changes), [SHEET, SOURCE]),
        "tickets.json": ("ticket_changes_and_team_days", len(ticket_rows), [SHEET, RULES]),
        "team-metrics.json": ("array_of_team_records", len(team_stat), [SHEET, RULES]),
        "final-map.json": ("station_and_edge_tables", len(stations), [SHEET, MAP]),
        "validation.json": ("validation_report", 1, [SHEET, MAP]),
    }
    for name, (layout, rows, sources) in named.items():
        b = (out / name).read_bytes()
        file_entries[name] = dict(layout=layout, records=rows, sources=sources,
                                  bytes=len(b), sha256=sha256(b).hexdigest())
    for name, row in file_entries.items():
        row["description"] = DESCRIPTIONS.get(name, "Existující tabulkový export: " + name.removesuffix(".json"))
    manifest = dict(schema_version=1, time_zone=TZ.key, start=fmt(start), end=fmt(end), team_ids=team_ids,
                    sources=dict(workbook=SHEET, archived_inputs=ARCHIVE, audited_scripts=SCRIPTS,
                                 rules=RULES, game_history=SOURCE, final_map=MAP),
                    files=file_entries, documentation="../../docs/archive-data.md",
                    known_limitations=["Zemunski klan remains 736 tram and 936 total, official 737 and 937.",
                    "Existing header_then_rows files preserve their Sheets display strings; use schemas and explicit parsing.",
                    "Minutely states do not represent intermediate within-minute events. See events.json.",
                    "Ticket states are derived; unrecorded actions or backend balances are not available."])
    write(out / "manifest.json", manifest)
    print(json.dumps(report, ensure_ascii=False, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--matrices", type=Path, required=True)
    parser.add_argument("--map", type=Path, required=True)
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--live-checks", type=Path, help="Optional JSON: live tab arrays daily/results/minute_tail (unformatted values)")
    args = parser.parse_args()
    build(args.model, args.matrices, args.map, args.repo, args.out, args.live_checks)


if __name__ == "__main__":
    main()
