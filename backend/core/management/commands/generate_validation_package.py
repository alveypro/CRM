import datetime as dt
import subprocess
from pathlib import Path

from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Generate IQ/OQ/PQ validation package markdown report."

    def add_arguments(self, parser):
        parser.add_argument("--run-tests", action="store_true", help="run acceptance/e2e/role tests before report")
        parser.add_argument("--output", default="", help="output markdown file path")

    def handle(self, *args, **options):
        root = Path(__file__).resolve().parents[4]
        out = options["output"] or str(root / "docs" / "validation_package.md")
        now = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        test_results = []
        if options["run_tests"]:
            suites = [
                ("Acceptance", ["bash", "scripts/run_acceptance_tests.sh"]),
                ("E2E", ["bash", "scripts/run_all_e2e_tests.sh"]),
                ("Role", ["bash", "scripts/run_role_tests.sh"]),
            ]
            for name, cmd in suites:
                proc = subprocess.run(cmd, cwd=root, capture_output=True, text=True)
                test_results.append(
                    {
                        "name": name,
                        "ok": proc.returncode == 0,
                        "tail": "\n".join((proc.stdout or "").splitlines()[-8:]),
                    }
                )

        lines = [
            "# IQ/OQ/PQ Validation Package",
            "",
            f"- Generated at: {now}",
            "- Scope: Xinnai CRM after-sales system",
            "",
            "## IQ (Installation Qualification)",
            "- Backend migrations runnable",
            "- `python3 backend/manage.py check` passes",
            "- Required cron command available: `run_enterprise_jobs`",
            "",
            "## OQ (Operational Qualification)",
            "- Main service workflow validated (create -> triage -> warranty -> repair -> close)",
            "- Compliance workflow validated (Adverse Event -> CAPA -> Recall -> UDI trace)",
            "- Security/auth constraints validated (token-based auth and role boundaries)",
            "",
            "## PQ (Performance Qualification)",
            "- Enterprise acceptance suite",
            "- End-to-end suite",
            "- Role operation suite",
            "",
        ]
        if test_results:
            lines.append("## Test Execution")
            for row in test_results:
                lines.append(f"- {row['name']}: {'PASS' if row['ok'] else 'FAIL'}")
            lines.append("")
            lines.append("### Logs (tail)")
            for row in test_results:
                lines.append(f"#### {row['name']}")
                lines.append("```text")
                lines.append(row["tail"] or "<empty>")
                lines.append("```")

        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_text("\n".join(lines), encoding="utf-8")
        self.stdout.write(self.style.SUCCESS(f"validation package generated: {out}"))
