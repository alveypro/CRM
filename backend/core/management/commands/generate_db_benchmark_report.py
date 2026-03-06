import json
from pathlib import Path

from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Generate benchmark comparison report for SQLite vs PostgreSQL stress results."

    @staticmethod
    def _read_json(path):
        if not path:
            return None
        p = Path(path)
        if not p.exists():
            return None
        return json.loads(p.read_text(encoding="utf-8"))

    @staticmethod
    def _pct_improve(base, new):
        if base in [None, 0]:
            return "n/a"
        diff = (base - new) / base * 100
        return f"{diff:.1f}%"

    def add_arguments(self, parser):
        parser.add_argument("--sqlite-json", required=True, help="sqlite stress json file")
        parser.add_argument("--postgres-json", default="", help="postgres stress json file")
        parser.add_argument("--output", default="docs/db_benchmark_report.md", help="output markdown path")

    def handle(self, *args, **options):
        sqlite_data = self._read_json(options["sqlite_json"])
        pg_data = self._read_json(options.get("postgres_json", ""))
        if not sqlite_data:
            raise SystemExit("sqlite json not found or invalid")

        rows = [
            ("create_p50_ms", sqlite_data["stress_create"]["p50_ms"], (pg_data or {}).get("stress_create", {}).get("p50_ms")),
            ("create_p95_ms", sqlite_data["stress_create"]["p95_ms"], (pg_data or {}).get("stress_create", {}).get("p95_ms")),
            ("create_p99_ms", sqlite_data["stress_create"]["p99_ms"], (pg_data or {}).get("stress_create", {}).get("p99_ms")),
            ("create_avg_ms", sqlite_data["stress_create"]["avg_ms"], (pg_data or {}).get("stress_create", {}).get("avg_ms")),
            ("update_p50_ms", sqlite_data["stress_update"]["p50_ms"], (pg_data or {}).get("stress_update", {}).get("p50_ms")),
            ("update_p95_ms", sqlite_data["stress_update"]["p95_ms"], (pg_data or {}).get("stress_update", {}).get("p95_ms")),
            ("update_p99_ms", sqlite_data["stress_update"]["p99_ms"], (pg_data or {}).get("stress_update", {}).get("p99_ms")),
            ("update_avg_ms", sqlite_data["stress_update"]["avg_ms"], (pg_data or {}).get("stress_update", {}).get("avg_ms")),
        ]

        lines = [
            "# DB Benchmark Report",
            "",
            f"- sqlite report: `{options['sqlite_json']}`",
            f"- postgres report: `{options.get('postgres_json') or '<not provided>'}`",
            "",
            "| Metric | SQLite | PostgreSQL | Improvement (lower is better) |",
            "|---|---:|---:|---:|",
        ]
        for name, sqlite_v, pg_v in rows:
            pg_str = f"{pg_v:.2f}" if isinstance(pg_v, (int, float)) else "n/a"
            improve = self._pct_improve(sqlite_v, pg_v) if isinstance(pg_v, (int, float)) else "n/a"
            lines.append(f"| {name} | {sqlite_v:.2f} | {pg_str} | {improve} |")

        lines.extend(
            [
                "",
                "## Notes",
                "- This report compares stress test latency metrics from the same script and payload mix.",
                "- `fuzz failures` should be high by design because fuzz sends invalid payloads.",
            ]
        )

        out = Path(options["output"])
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text("\n".join(lines), encoding="utf-8")
        self.stdout.write(self.style.SUCCESS(f"db benchmark report generated: {out}"))
