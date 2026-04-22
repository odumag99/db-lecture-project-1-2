from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
PYTHON_BIN = PROJECT_ROOT / ".venv" / "bin" / "python"
PROMPT = "DB_2018-15042> "


def prepare_workspace() -> tempfile.TemporaryDirectory[str]:
    temp_dir = tempfile.TemporaryDirectory()
    workspace = Path(temp_dir.name)
    shutil.copy2(PROJECT_ROOT / "run.py", workspace / "run.py")
    shutil.copy2(PROJECT_ROOT / "grammar.lark", workspace / "grammar.lark")
    return temp_dir


def run_program(workspace: Path, sql: str) -> str:
    result = subprocess.run(
        [str(PYTHON_BIN), "run.py"],
        input=sql,
        text=True,
        capture_output=True,
        cwd=workspace,
        check=True,
    )
    return result.stdout.replace(PROMPT, "")


class Project12CLITest(unittest.TestCase):
    maxDiff = None

    def test_create_show_explain(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "\n".join(
                    [
                        "create table branch (branch_name char(15) not null, primary key (branch_name));",
                        "create table account (account_number int not null, branch_name char(15), balance int, primary key (account_number), foreign key (branch_name) references branch(branch_name));",
                        "show tables;",
                        "explain account;",
                        "exit;",
                    ]
                )
                + "\n",
            )

        self.assertIn("'branch' table is created", output)
        self.assertIn("'account' table is created", output)
        self.assertIn("account\nbranch", output)
        self.assertIn("column_name | type | null | key", output)
        self.assertIn("account_number | int | N | PRI", output)
        self.assertIn("branch_name | char(15) | Y | FOR", output)

    def test_insert_select_and_char_truncation(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "\n".join(
                    [
                        "create table alpha (id int not null, name char(3), primary key (id));",
                        'insert into alpha (name, id) values ("abcdef", 2);',
                        "select * from alpha;",
                        "exit;",
                    ]
                )
                + "\n",
            )

        self.assertIn("The row is inserted", output)
        self.assertIn("ID | NAME", output)
        self.assertIn("2 | abc", output)
        self.assertIn("1 row in set", output)

    def test_reference_related_errors(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "\n".join(
                    [
                        "create table parent (id int not null, primary key (id));",
                        "create table child (id int not null, pid int, primary key (id), foreign key (pid) references parent(id));",
                        "drop table parent;",
                        "truncate table parent;",
                        "exit;",
                    ]
                )
                + "\n",
            )

        self.assertIn("Drop table has failed: 'parent' is referenced by another table", output)
        self.assertIn("Truncate table has failed: 'parent' is referenced by another table", output)

    def test_rename_updates_reference_metadata(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "\n".join(
                    [
                        "create table parent (id int not null, primary key (id));",
                        "create table child (id int not null, pid int, primary key (id), foreign key (pid) references parent(id));",
                        "rename table parent to guardian;",
                        "drop table guardian;",
                        "show tables;",
                        "exit;",
                    ]
                )
                + "\n",
            )

        self.assertIn("'guardian' is renamed", output)
        self.assertIn("Drop table has failed: 'guardian' is referenced by another table", output)
        self.assertIn("child\nguardian", output)

    def test_schema_persists_across_runs(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            first_output = run_program(
                workspace,
                "\n".join(
                    [
                        "create table persist_me (id int not null, primary key (id));",
                        "exit;",
                    ]
                )
                + "\n",
            )
            second_output = run_program(
                workspace,
                "\n".join(
                    [
                        "show tables;",
                        "exit;",
                    ]
                )
                + "\n",
            )

        self.assertIn("'persist_me' table is created", first_output)
        self.assertIn("persist_me", second_output)
        self.assertIn("1 row in set", second_output)

    def test_out_of_scope_select_stops_following_queries(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "\n".join(
                    [
                        "create table alpha (id int not null, primary key (id)); select * from alpha where id = 1; show tables;",
                        "exit;",
                    ]
                )
                + "\n",
            )

        self.assertIn("'alpha' table is created", output)
        self.assertIn("Syntax error", output)
        self.assertNotIn("0 rows in set", output)
        self.assertNotIn("alpha\n", output)


if __name__ == "__main__":
    unittest.main(verbosity=2)
