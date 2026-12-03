from pathlib import Path

from sqlalchemy import (
    JSON,
    Column,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    create_engine,
    event,
    insert,
    select,
)
from sqlalchemy.dialects.sqlite import insert as upsert

meta = MetaData()
runs = Table("runs", meta, Column("id", Integer, primary_key=True), Column("seed", Integer),
             Column("scenario_id", String), Column("warmup_days", Integer))  # fmt: skip
fault_journal = Table("fault_journal", meta, Column("run_id", Integer, index=True), Column("sim_min", Integer),
                      Column("action", String), Column("fault", JSON))  # fmt: skip
config_changes = Table("config_changes", meta, Column("run_id", Integer), Column("sim_min", Integer),
                       Column("node", String), Column("version", Integer), Column("kind", String),
                       Column("hash", String), Index("ix_config_changes_run_time", "run_id", "sim_min"))  # fmt: skip
signals = Table("signals", meta, Column("run_id", Integer), Column("signal_id", String), Column("sim_min", Integer),
                Column("detector", String), Column("scope", String), Column("severity", String), Column("data", JSON),
                Index("ix_signals_run_time", "run_id", "sim_min"))  # fmt: skip
incidents = Table("incidents", meta, Column("run_id", Integer, primary_key=True),
                  Column("incident_id", String, primary_key=True), Column("status", String),
                  Column("severity", String), Column("opened_sim_min", Integer), Column("data", JSON),
                  Index("ix_incidents_run_time", "run_id", "opened_sim_min"))  # fmt: skip
metric_buckets = Table("metric_buckets", meta, Column("run_id", Integer), Column("sim_min", Integer),
                       Column("data", JSON), Index("ix_metric_buckets_run_time", "run_id", "sim_min"))  # fmt: skip


class Store:
    """SQLite (WAL). The replay runner is the only writer; it writes once per step that closed a bucket."""

    def __init__(self, path: str):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = create_engine(f"sqlite:///{path}")
        event.listen(
            self.db, "connect", lambda conn, _: conn.execute("PRAGMA journal_mode=WAL")
        )
        meta.create_all(self.db)

    def new_run(self, seed: int, scenario_id: str, warmup_days: int) -> int:
        with self.db.begin() as c:
            row = {"seed": seed, "scenario_id": scenario_id, "warmup_days": warmup_days}
            return c.execute(insert(runs).values(**row)).inserted_primary_key[0]

    def save(self, run_id: int, journal, changes, sigs, incs, buckets) -> None:
        with self.db.begin() as c:
            if journal:
                c.execute(
                    insert(fault_journal), [{"run_id": run_id, **e} for e in journal]
                )
            if changes:
                c.execute(
                    insert(config_changes), [{"run_id": run_id, **e} for e in changes]
                )
            if sigs:
                c.execute(insert(signals), [
                    {"run_id": run_id, "signal_id": s["signal_id"], "sim_min": s["sim_min"], "detector": s["detector"],
                     "scope": f"{s['scope_type']}:{s['scope_id']}", "severity": s["severity_hint"], "data": s}
                    for s in sigs
                ])  # fmt: skip
            for i in incs:
                row = {"status": i["status"], "severity": i["severity"], "data": i}
                stmt = upsert(incidents).values(run_id=run_id, incident_id=i["incident_id"],
                                                opened_sim_min=i["opened_sim_min"], **row)  # fmt: skip
                c.execute(
                    stmt.on_conflict_do_update(
                        index_elements=["run_id", "incident_id"], set_=row
                    )
                )
            if buckets:
                c.execute(
                    insert(metric_buckets),
                    [
                        {"run_id": run_id, "sim_min": b["sim_min"], "data": b}
                        for b in buckets
                    ],
                )

    def journal(self, run_id: int) -> list[dict] | None:
        with self.db.connect() as c:
            if c.execute(select(runs.c.id).where(runs.c.id == run_id)).first() is None:
                return None
            q = select(
                fault_journal.c.sim_min, fault_journal.c.action, fault_journal.c.fault
            )
            return [
                dict(r._mapping)
                for r in c.execute(q.where(fault_journal.c.run_id == run_id))
            ]
