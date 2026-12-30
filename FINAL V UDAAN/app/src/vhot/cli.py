"""Command line: `vhot validate`, `vhot plan`, `vhot bench`, `vhot serve`, `vhot worker`,
`vhot user`."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from vhot import __version__
from vhot.config import load_config
from vhot.demand import load_demand
from vhot.bench import compare, format_table
from vhot.cpsat import SolverSettings, plan_cpsat
from vhot.greedy import plan_greedy
from vhot.plan import clock, verify_plan, write_sorties_csv

DEFAULT_CONFIG = Path(__file__).resolve().parents[2] / "config"


def _validate(args: argparse.Namespace) -> int:
    cfg, report = load_config(args.config)
    if cfg is not None:
        cal = cfg.calendar
        print(f"Planning period : {cal.start} to {cal.end} ({cal.calendar_days} calendar days)")
        print(f"Operational days: {cal.operational_days} ({cal.basis})")
        print(f"Fleet allowance : {cal.daily_allowance_h(cfg.budgets.global_ceiling_h):.2f} h per "
              f"operational day ({cfg.rules.decisions.daily_fleet_allowance_mode.value.value})")
        for u in cfg.fleet.units:
            print(f"Unit {u.label:<11}: bases {', '.join(u.bases)}; {len(u.posts)} forward posts; "
                  f"aircraft {', '.join(a.id for a in cfg.aircraft_of_unit(u.id))}")
        for p in cfg.budgets.pools:
            ceiling = f"{p.ceiling_h:g} h" if p.ceiling_h is not None else "no own ceiling (shares the total)"
            print(f"Budget pool {p.id}: {ceiling} for {', '.join(p.bases)}")
        print(f"Global ceiling  : {cfg.budgets.global_ceiling_h:g} h")
        print(f"Aircraft        : " + "; ".join(
            f"{a.id} at {'/'.join(a.bases)}{' (shared, home ' + a.home + ')' if a.is_shared else ''}"
            for a in cfg.fleet.aircraft))

        if args.demand:
            demand, d_report = load_demand(args.demand, cfg)
            report.extend(d_report)
            print(f"Demand          : {len(demand.records)} rows, "
                  f"{demand.total_passengers} passengers, {demand.total_cargo_kg:g} kg cargo, "
                  f"at least {demand.min_sorties(cfg)} sorties needed")
    print()
    print(report.format())

    if not report.ok:
        return 1
    if args.strict and report.warnings:
        print("Failed: --strict treats warnings as errors.")
        return 1
    return 0


def _load(args: argparse.Namespace):
    cfg, report = load_config(args.config)
    if cfg is None or not report.ok:
        print(report.format())
        return None, None
    demand, d_report = load_demand(args.demand, cfg)
    if not d_report.ok:
        print(d_report.format())
        return None, None
    return cfg, demand


def _settings(args: argparse.Namespace) -> SolverSettings:
    return SolverSettings(work_limit=args.work_limit, workers=args.workers)


def _plan(args: argparse.Namespace) -> int:
    cfg, demand = _load(args)
    if cfg is None:
        return 1

    if args.engine == "cpsat":
        plan = plan_cpsat(cfg, demand, _settings(args))
    else:
        plan = plan_greedy(cfg, demand)
    check = verify_plan(plan, cfg, demand)

    if not args.summary:
        for day, items in plan.by_day().items():
            print(f"\n{day}  ({len(items)} sorties, {sum(s.flying_min for s in items) / 60:.2f} h)")
            for s in items:
                move = (f"  reposition {s.transit_from}->{s.base} at {clock(s.transit_depart)};"
                        if s.transit_from else "")
                home = f"  back to {s.return_to} by {clock(s.end)}" if s.return_to else ""
                print(f"  {s.aircraft:<6} {s.base}->{s.helipad:<4} {clock(s.takeoff)}-{clock(s.landing)}"
                      f"  {s.passengers} pax {s.cargo_kg:>5g} kg  P-{s.priority.value:<3}"
                      f"{'  (from ' + str(s.demand_day) + ')' if s.demand_day != s.day else ''}"
                      f"{move}{home}")

    allowance = cfg.calendar.daily_allowance_h(cfg.budgets.global_ceiling_h) * 60
    busy_days = sum(1 for items in plan.by_day().values()
                    if sum(s.flying_min for s in items) > allowance)
    print("\nSummary")
    print(f"  Sorties        : {len(plan.sorties)}")
    print(f"  Passengers     : {plan.passengers} of {demand.total_passengers} flown")
    print(f"  Cargo          : {plan.cargo_kg:g} of {demand.total_cargo_kg:g} kg flown")
    for p in cfg.budgets.pools:
        print(f"  Pool {p.id:<16}: {plan.flying_min(p.id) / 60:.2f} of "
              f"{cfg.pool_ceiling_min(p.id) / 60:g} h")
    print(f"  Global         : {plan.flying_min() / 60:.2f} of {cfg.budgets.global_ceiling_h:g} h")
    print(f"  Days above the {allowance / 60:.2f} h fleet allowance: {busy_days}")
    print(f"  Demand items carried to a later day: {plan.carried_forward}")
    if plan.stats:
        print("  Solver days    : " + ", ".join(f"{k.replace('_', ' ')} {v}"
                                                for k, v in plan.stats.items()))
    if plan.unmet:
        print(f"  Unmet demand   : {len(plan.unmet)} item(s)")
        for u in plan.unmet:
            print(f"    {u.demand_day} {u.base}->{u.helipad:<4} P-{u.priority.value:<3} "
                  f"{u.passengers} pax {u.cargo_kg:g} kg - {u.reason}")

    if args.out:
        write_sorties_csv(plan, args.out)
        print(f"  Sorties written to {args.out}")

    print("\nPlan check: " + ("all hard rules hold" if check.ok else "FAILED"))
    if not check.ok:
        print(check.format())
        return 2
    return 0


def _bench(args: argparse.Namespace) -> int:
    cfg, demand = _load(args)
    if cfg is None:
        return 1
    rows = compare(cfg, demand, _settings(args))
    print(format_table(rows))
    return 0 if all(r.valid for r in rows) else 2


def _serve(args: argparse.Namespace) -> int:
    import uvicorn

    from vhot.api import create_app

    app = create_app(args.config, solver=SolverSettings(work_limit=args.work_limit,
                                                         workers=args.workers),
                     queue_url=args.redis_url)
    if args.redis_url or os.environ.get("VHOT_REDIS_URL"):
        print("Plans are queued in Redis: start at least one `vhot worker` to run them.")
    shown = "localhost" if args.host in ("127.0.0.1", "0.0.0.0") else args.host
    print(f"VAJR UDAAN web app: http://{shown}:{args.port}   API docs: http://{shown}:{args.port}/docs")
    if args.host == "0.0.0.0":
        print("Listening on all network interfaces: other machines can reach it at "
              f"http://<this-machine-IP>:{args.port}")
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")
    return 0


def _worker(args: argparse.Namespace) -> int:
    from vhot.jobs import configure_worker, redis_url, run_worker

    url = args.redis_url or redis_url()
    if not url:
        print("vhot worker needs a Redis URL: --redis-url or VHOT_REDIS_URL "
              "(e.g. redis://localhost:6379/0)", file=sys.stderr)
        return 2
    cfg, report = load_config(args.config)
    if cfg is None or not report.ok:
        print(report.format(), file=sys.stderr)
        return 1
    configure_worker(args.config)
    print(f"VAJR UDAAN plan worker: settings {args.config}, waiting for plans on the queue")
    run_worker(url, burst=args.burst)
    return 0


def _password(args: argparse.Namespace) -> str:
    import getpass

    if args.password_stdin:
        return sys.stdin.readline().rstrip("\n")
    first = getpass.getpass("Password (at least 8 characters): ")
    if getpass.getpass("Same password again: ") != first:
        raise SystemExit("The passwords do not match.")
    return first


def _user(args: argparse.Namespace) -> int:
    """Accounts are managed in the web app by an ADMIN; this makes the first one and
    rescues a locked-out ADMIN. Uses VHOT_DB_URL (default data/vhot.db)."""
    from sqlalchemy import select

    from vhot.auth import AuthError, create_user, reset_password
    from vhot.db import User, database_url, make_engine, make_sessionmaker, prepare

    cfg, report = load_config(args.config)
    if cfg is None or not report.ok:
        print(report.format(), file=sys.stderr)
        return 1
    url = database_url()
    engine = make_engine(url)
    prepare(engine, url)
    try:
        with make_sessionmaker(engine)() as s:
            if args.user_cmd == "list":
                for u in s.scalars(select(User).order_by(User.role, User.username)):
                    flags = [] if u.active else ["inactive"]
                    if u.must_change_password:
                        flags.append("must change password")
                    print(f"{u.username:<20} {u.role:<10} {','.join(u.bases or []):<22} "
                          f"{u.full_name}  {' '.join(f'({f})' for f in flags)}")
                return 0
            if args.user_cmd == "add":
                u = create_user(s, cfg, "server console", username=args.username,
                                full_name=args.name or "", role=args.role,
                                password=_password(args), bases=args.base or [])
                print(f"Created {u.role} {u.username}. They must change the password at first sign-in.")
                return 0
            u = s.scalar(select(User).where(User.username == args.username.lower()))
            if u is None:
                print(f"No user {args.username}.", file=sys.stderr)
                return 1
            reset_password(s, "server console", u.id, _password(args))
            print(f"Password of {u.username} reset; they must change it at the next sign-in.")
            return 0
    except AuthError as exc:
        print(f"Refused: {exc}", file=sys.stderr)
        return 1
    finally:
        engine.dispose()


def _solver_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--work-limit", type=float, default=SolverSettings.work_limit,
                        help="CP-SAT deterministic work limit per solve stage (default %(default)s)")
    parser.add_argument("--workers", type=int, default=SolverSettings.workers,
                        help="CP-SAT search workers (default %(default)s)")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="vhot", description="VAJR UDAAN helicopter sortie planner")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    v = sub.add_parser("validate", help="check settings and, optionally, a demand CSV")
    v.add_argument("--config", type=Path, default=DEFAULT_CONFIG, help="settings folder")
    v.add_argument("--demand", type=Path, help="demand CSV to check")
    v.add_argument("--strict", action="store_true", help="fail on warnings too")
    v.set_defaults(func=_validate)

    p = sub.add_parser("plan", help="build a greedy sortie plan from a demand CSV")
    p.add_argument("--config", type=Path, default=DEFAULT_CONFIG, help="settings folder")
    p.add_argument("--demand", type=Path, required=True, help="demand CSV")
    p.add_argument("--out", type=Path, help="write the sorties to this CSV")
    p.add_argument("--summary", action="store_true", help="print the summary only")
    p.add_argument("--engine", choices=("greedy", "cpsat"), default="greedy",
                   help="greedy (fast) or cpsat (optimal per day, never worse than greedy)")
    _solver_args(p)
    p.set_defaults(func=_plan)

    b = sub.add_parser("bench", help="compare greedy and CP-SAT on one demand file")
    b.add_argument("--config", type=Path, default=DEFAULT_CONFIG, help="settings folder")
    b.add_argument("--demand", type=Path, required=True, help="demand CSV")
    _solver_args(b)
    b.set_defaults(func=_bench)

    w = sub.add_parser("serve", help="run the web app and API")
    w.add_argument("--config", type=Path, default=DEFAULT_CONFIG, help="settings folder")
    w.add_argument("--host", default="127.0.0.1",
                   help="127.0.0.1 = this machine only; 0.0.0.0 = whole network")
    w.add_argument("--port", type=int, default=8000)
    w.add_argument("--redis-url", help="queue plans in Redis for `vhot worker` "
                   "(default: VHOT_REDIS_URL; none = plan inside the server)")
    _solver_args(w)
    w.set_defaults(func=_serve)

    k = sub.add_parser("worker", help="run queued plans (needs Redis)")
    k.add_argument("--config", type=Path, default=DEFAULT_CONFIG, help="settings folder")
    k.add_argument("--redis-url", help="default: VHOT_REDIS_URL")
    k.add_argument("--burst", action="store_true", help="stop when the queue is empty")
    k.set_defaults(func=_worker)

    u = sub.add_parser("user", help="make the first ADMIN login, or reset a password")
    u.add_argument("--config", type=Path, default=DEFAULT_CONFIG, help="settings folder")
    usub = u.add_subparsers(dest="user_cmd", required=True)
    ua = usub.add_parser("add", help="add a login")
    ua.add_argument("username")
    ua.add_argument("--role", required=True, choices=("ADMIN", "DIVAQ", "MANAGER", "BAQ"))
    ua.add_argument("--name", help="full name / appointment")
    ua.add_argument("--base", action="append", help="BAQ base (repeat for more than one)")
    ua.add_argument("--password-stdin", action="store_true", help="read the password from stdin")
    ur = usub.add_parser("reset-password", help="set a temporary password")
    ur.add_argument("username")
    ur.add_argument("--password-stdin", action="store_true", help="read the password from stdin")
    usub.add_parser("list", help="list logins")
    u.set_defaults(func=_user)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
