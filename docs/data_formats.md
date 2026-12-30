# VAJR UDAAN data formats

All CSV files must be saved as **CSV UTF-8**. Excel's "CSV UTF-8 (Comma delimited)" works.

## Demand CSV

Dates may be written as `YYYY-MM-DD`, `DD-MM-YYYY` or `DD/MM/YYYY`. Month-first dates
(`MM/DD/YYYY`) are not accepted.

### Long layout (preferred)

One row per date, base, forward post and priority.

| Column | Required | Meaning |
|---|---|---|
| `date` | yes | Day the demand must be flown |
| `base` | when needed | Base the load starts from: `Chowkibal`, `Zangli` or `Sonarwain`. May be left out when only one base flies to the post; in a demand list uploaded for a base it defaults to that base |
| `helipad` | yes | Forward post, `Y6` to `Y21` (placeholder names) |
| `passengers` | yes | Whole number, 0 or more. Blank = 0 |
| `cargo_kg` | no | Number, 0 or more, at most 3 decimal places. Blank = 0 |
| `priority` | yes | `I` or `II` (also accepted: `1`, `2`, `P1`, `P2`, `Priority I`) |

```
date,base,helipad,passengers,cargo_kg,priority
14/12/2026,Zangli,Y6,4,120,I
14/12/2026,Sonarwain,Y17,6,0,II
```

### From -> To

A load may go between any two places of the base's unit: base -> post, post -> post,
post -> base or base -> base. Use `from` and `to` (`to` is the same as `helipad`):

| Column | Meaning |
|---|---|
| `from` | Where the load is picked up: a base or forward post of the unit. Blank = the base |
| `to` | Where it is set down: a base or forward post of the unit, not the same as `from` |

```
date,base,from,to,passengers,cargo_kg,priority
14/12/2026,Zangli,Zangli,Y6,2,0,I
14/12/2026,Zangli,Y6,Y8,1,50,II
14/12/2026,Zangli,Y8,Chowkibal,3,0,II
```

Rejected: `SAME_PLACE` (from = to), `OUTSIDE_UNIT` (a place of the other unit),
`UNKNOWN_PLACE`, `NO_ROUTE` (no helicopter of the unit has a flight time between them).

**Planning:**
- A sortie takes off from a base, calls at places to pick up and set down loads, and lands
  at a base of the helicopter. That base may differ from the take-off base.
- Loads are combined on one sortie when the load on board stays within capacity on every
  leg.
- A sortie calls at no more than `max_stops_per_sortie` places (4, in `rules.yaml`).
- A load may be split over several sorties.
- Every helicopter ends the day at its home base (HEP-1 Zangli, HEP-2 and HEP-3 Sonarwain).
- Loads from a base to a post it serves are planned as before, and the optimiser (CP-SAT)
  still solves days that have only those. A day with any other From -> To load is planned
  by the pick-up and set-down rules (the plan's statistics count it as `days_from_to`).

### Round trip (to and fro)

A line may instead be a round trip: the load flies From -> To, halts there, and is flown
back To -> From the same day. Add two columns:

| Column | Meaning |
|---|---|
| `trip` | `round` for a round trip; blank or `one-way` for a one-way From -> To line |
| `halt_min` | Round trip only: whole minutes the load stays at `to` before flying back (0 to 600). A `halt_min` without `trip` also means a round trip |

```
date,base,from,to,passengers,cargo_kg,priority,trip,halt_min
14/12/2026,Zangli,Zangli,Y11,2,0,I,round,60
14/12/2026,Zangli,Zangli,Y8,1,0,II,,
```

Rejected: `BAD_TRIP` (another trip type), `BAD_HALT` (no halt, or not 0 to 600 minutes),
`NO_ROUTE` (no flight time from `to` back to `from`).

**Planning:** the way there is planned like any From -> To load, on a sortie it may share
with other loads. Once it is set down, the way back may leave no earlier than the set-down
time plus the halt. It is picked up by a later sortie that calls there, or by a sortie of its
own that takes off just in time. If the halt is short, the helicopter may instead wait there
on the same sortie. During a long halt the helicopter flies other loads. A move is made only
if every round trip already flown out can still come back that day, so no load is left at
the far end. A round trip that cannot come back the same day is not flown out (carried
forward, or reported unmet). The plan checker reports `ROUND_TRIP` if a load comes back
before its halt is over, or not the same day. Passengers flown counts a round trip's load
twice (there and back).

### Wide layout

One row per date and one column per forward post. Values are passengers only, all
Priority II; use the long layout for cargo or Priority I.

```
date,Y6,Y7,...,Y21
14/12/2026,4,0,...,0
```

### What is rejected

Unknown posts or bases, a base with no route to the post, a missing base where two bases
fly to the post, a missing `priority` column, dates outside the planning period, negative
or fractional passenger counts, negative cargo, priorities other than I / II, and the same
date + base + post + priority given twice. A BAQ's list may only name that BAQ's bases.
Demand on a listed non-operational date is a warning.

## Settings folder (`config/`)

| File | Contents |
|---|---|
| `fleet.yaml` | Bases, helipads, aircraft (with the bases each serves and its daily limit), transit times between bases |
| `routes.csv` | `base,helipad,round_trip_h,verified,source`: one row per flyable route |
| `budgets.yaml` | Global ceiling and budget pools; every base belongs to exactly one pool |
| `rules.yaml` | Planning period, downtime, default load capacity, service time, day window and open decisions |
| `capacity.csv` | `aircraft,payload_kg`: each helicopter's load carrying capacity (manager only) |

Routes are confirmed only by the Heptr Management Officer's **Route Enable / Route Disable**
(Heptr Management -> Routes & flight times). The `verified` columns are still accepted in
the files but are not needed and give no warning. Any decision with `confirmed: false` is
listed as a warning on every run.

## Load units and capacity

Load is counted in units: **1 passenger = 1 unit = 100 kg**, and **1 unit of cargo = 100 kg**.
Cargo may be part of a unit (0.5 unit = 50 kg). The unit weight is
`passenger_equivalent_kg` in `rules.yaml`. BAQs type cargo in units on the demand form; it is
stored, and given in a CSV file, as `cargo_kg`.

Each helicopter's load carrying capacity per sortie is in `config/capacity.csv`, set by the
Heptr Management Officer under Helicopters & routes → Load capacity (no other role may change
it). A helicopter not listed carries `capacity.max_payload_kg` from `rules.yaml` (500 kg).
A sortie carries passengers x 100 kg + cargo kg up to that capacity; there is no separate seat
limit unless `capacity.max_passengers` is set.

```
aircraft,payload_kg
HEP-1,500
HEP-2,500
HEP-3,500
```

Every report gives the **Total load** of each sortie: units (passengers + cargo kg / 100) and
kg (passengers x 100 + cargo kg).

## Minimum sorties

A demand row needs at least `max(ceil(passengers / seats), ceil((passengers x 100 + cargo_kg) / capacity))`
sorties, using the largest helicopter's capacity (and the seat limit, if one is set).

## Helicopter flight times (`config/legs.csv`)

Each helicopter's own one-way flight time between two places it flies to, the same in
both directions. Entered by the Heptr Management Officer on the *Helicopters & routes*
page (Flight times tab), or edited here.

| Column | Required | Meaning |
|---|---|---|
| `aircraft` | yes | `HEP-1`, `HEP-2`, ... |
| `from`, `to` | yes | A base of the helicopter or a helipad one of its bases serves |
| `time_h` | yes | Hours, more than 0 and at most 6 |
| `verified` | no | Not needed: a route is confirmed by Route Enable / Route Disable |
| `source` | no | Where the figure came from |

```
aircraft,from,to,time_h,verified,source
HEP-1,Zangli,Y6,0.45,true,Flight log
HEP-1,Y6,Y7,0.1,true,Flight log
```

Where a helicopter has no leg of its own, a base-helipad leg is half that route's round
trip in `routes.csv`, and a base-base leg is the transit time in `fleet.yaml`. A
helipad-to-helipad leg exists only here: without it the helicopter does not fly between
those two helipads in one sortie.

## Halting time

`halts.csv` (optional): each helicopter's minutes on the ground at a place. The Heptr
Management Officer sets them under Helicopters & routes > Routes & flight times, at the end
of each helicopter's tab.

| Column | Required | Meaning |
|---|---|---|
| `aircraft` | yes | `HEP-1`, `HEP-2`, ... |
| `place` | yes | one of its bases or a helipad its bases serve |
| `halt_min` | yes | whole minutes, 0 to 180 |

At a forward helipad the halt applies each time the helicopter calls there; a helipad not
listed uses `halt_min` for the helicopter in `fleet.yaml` (0). At a base it applies after
each landing, on top of the turnaround, before the helicopter flies again; a base not listed
has none. Halts are ground time (not charged as flying hours unless
`halt_counts_as_flying_hours` is set) but make the sortie longer, so the planner compares
routes with them included and fits them into the helicopter's flying timings.

```csv
aircraft,place,halt_min
HEP-1,Y6,15
HEP-1,Zangli,20
```

## Flying timings

Entered per helicopter and day by the Heptr Management Officer (Helicopters & routes >
Flying timings), stored with the daily availability: the first take-off and the last
landing back at the home base, e.g. HEP-1 0900-1500 hrs. They must be within the flying
day (`earliest_takeoff` to `latest_landing`); not set means the whole flying day. The
flying hours available still apply inside them.
