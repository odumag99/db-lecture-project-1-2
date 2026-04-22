from __future__ import annotations

import os
import pty
import shutil
import subprocess
import time
import tempfile
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
RUN_PYTHON = ["uv", "run", "python"]
PROMPT = "DB_2018-15042> "


def prepare_workspace() -> tempfile.TemporaryDirectory[str]:
    temp_dir = tempfile.TemporaryDirectory()
    workspace = Path(temp_dir.name)
    shutil.copy2(PROJECT_ROOT / "run.py", workspace / "run.py")
    shutil.copy2(PROJECT_ROOT / "grammar.lark", workspace / "grammar.lark")
    return temp_dir


def run_program_raw(workspace: Path, sql: str) -> str:
    result = subprocess.run(
        [*RUN_PYTHON, "run.py"],
        input=sql,
        text=True,
        capture_output=True,
        cwd=workspace,
        check=True,
    )
    return result.stdout


def run_program(workspace: Path, sql: str) -> str:
    return run_program_raw(workspace, sql).replace(PROMPT, "")


def run_program_interactive(workspace: Path, sql: str) -> str:
    master_fd, slave_fd = pty.openpty()
    process = subprocess.Popen(
        [*RUN_PYTHON, "run.py"],
        stdin=slave_fd,
        stdout=slave_fd,
        stderr=slave_fd,
        cwd=workspace,
        close_fds=True,
    )
    os.close(slave_fd)

    output = bytearray()

    try:
        os.write(master_fd, sql.encode())
        while True:
            try:
                chunk = os.read(master_fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            output.extend(chunk)
            if process.poll() is not None:
                time.sleep(0.05)
    finally:
        os.close(master_fd)
        process.wait(timeout=5)

    return output.decode(errors="replace")


class Project12CLITest(unittest.TestCase):
    maxDiff = None

    def assert_prompt_message(self, output: str, message: str) -> None:
        self.assertIn(f"{PROMPT}{message}", output)

    def assert_unprompted_line(self, output: str, line: str) -> None:
        self.assertIn(line, output)
        self.assertNotIn(f"{PROMPT}{line}", output)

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

    def test_prompt_and_result_block_transcript_matches_spec(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program_interactive(
                workspace,
                "\n".join(
                    [
                        "create table alpha (id int, note char(4));",
                        'insert into alpha (id) values (1);',
                        "show tables;",
                        "explain alpha;",
                        "select * from alpha;",
                        "exit;",
                    ]
                )
                + "\n",
            ).replace("\r\n", "\n")

        self.assert_prompt_message(output, "'alpha' table is created")
        self.assert_prompt_message(output, "The row is inserted")
        self.assert_unprompted_line(output, "alpha")
        self.assert_unprompted_line(output, "column_name | type | null | key")
        self.assert_unprompted_line(output, "id | int | Y |")
        self.assert_unprompted_line(output, "note | char(4) | Y |")
        self.assert_unprompted_line(output, "ID | NOTE")
        self.assert_unprompted_line(output, "1 | null")
        self.assertIn("\n1 row in set\n", output)
        self.assertNotIn(f"\n{PROMPT}1 row in set\n", output)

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

    def test_create_table_definition_errors(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "\n".join(
                    [
                        "create table dupcol (a int, a int);",
                        "create table duppk (a int, primary key (a), primary key (a));",
                        "create table badpkcol (a int, primary key (b));",
                        "create table badfkcol (a int, foreign key (b) references parent(id));",
                        "create table shortchar (a char(0));",
                        "exit;",
                    ]
                )
                + "\n",
            )

        self.assertIn("Create table has failed: column definition is duplicated", output)
        self.assertIn("Create table has failed: primary key definition is duplicated", output)
        self.assertIn(
            "Create table has failed: cannot define non-existing column 'b' as primary key",
            output,
        )
        self.assertIn(
            "Create table has failed: cannot define non-existing column 'b' as foreign key",
            output,
        )
        self.assertIn("Char length should be over 0", output)

    def test_reference_validation_errors(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "\n".join(
                    [
                        "create table parent (id int not null, code char(2), primary key (id));",
                        "create table comp (lefta int not null, leftb int not null, primary key (lefta, leftb));",
                        "create table missingtable (a int, foreign key (a) references ghost(id));",
                        "create table missingcolumn (a int, foreign key (a) references parent(missing));",
                        "create table nonpkref (a int, foreign key (a) references comp(lefta));",
                        "create table wrongtype (a char(2), foreign key (a) references parent(id));",
                        "create table wrongcharlen (a char(3), foreign key (a) references parent(code));",
                        "exit;",
                    ]
                )
                + "\n",
            )

        self.assertIn(
            "Create table has failed: foreign key references non existing table or column",
            output,
        )
        self.assertIn(
            "Create table has failed: foreign key references non primary key column",
            output,
        )
        self.assertIn("Create table has failed: foreign key references wrong type", output)

    def test_create_table_without_primary_key_is_allowed(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "\n".join(
                    [
                        "create table nopk (id int, note char(2));",
                        "explain nopk;",
                        "exit;",
                    ]
                )
                + "\n",
            )

        self.assertIn("'nopk' table is created", output)
        self.assertIn("id | int | Y |", output)
        self.assertIn("note | char(2) | Y |", output)

    def test_duplicate_table_and_case_insensitive_lookup(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "\n".join(
                    [
                        "create table CaseTable (ID int not null, primary key (ID));",
                        "create table casetable (id int not null, primary key (id));",
                        "explain CASETABLE;",
                        "exit;",
                    ]
                )
                + "\n",
            )

        self.assertIn("'casetable' table is created", output)
        self.assertIn("Create table has failed: table with the same name already exists", output)
        self.assertIn("id | int | N | PRI", output)

    def test_describe_and_desc_match_explain_shape(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "\n".join(
                    [
                        "create table sample (id int not null, note char(4), primary key (id));",
                        "describe sample;",
                        "desc sample;",
                        "exit;",
                    ]
                )
                + "\n",
            )

        self.assertGreaterEqual(output.count("column_name | type | null | key"), 2)
        self.assertGreaterEqual(output.count("id | int | N | PRI"), 2)
        self.assertGreaterEqual(output.count("note | char(4) | Y |"), 2)

    def test_show_tables_with_empty_catalog_reports_zero_rows(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program_interactive(
                workspace,
                "\n".join(
                    [
                        "show tables;",
                        "exit;",
                    ]
                )
                + "\n",
            ).replace("\r\n", "\n")

        self.assertIn("\n0 rows in set\n", output)
        self.assertNotIn(f"\n{PROMPT}0 rows in set\n", output)
        self.assertGreaterEqual(output.count("-----------------------------------------------------------------"), 2)

    def test_no_such_table_messages(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "\n".join(
                    [
                        "drop table missing;",
                        "truncate table missing;",
                        "rename table missing to renamed;",
                        "describe missing;",
                        "desc missing;",
                        "select * from missing;",
                        "insert into missing values (1);",
                        "exit;",
                    ]
                )
                + "\n",
            )

        self.assertIn("Drop table has failed: no such table", output)
        self.assertIn("Truncate table has failed: no such table", output)
        self.assertIn("Rename table has failed: no such table", output)
        self.assertIn("Describe has failed: no such table", output)
        self.assertIn("Desc has failed: no such table", output)
        self.assertIn("Select has failed: 'missing' does not exist", output)
        self.assertIn("Insert has failed: no such table", output)

    def test_rename_already_exists_error(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "\n".join(
                    [
                        "create table first (id int not null, primary key (id));",
                        "create table second (id int not null, primary key (id));",
                        "rename table first to second;",
                        "exit;",
                    ]
                )
                + "\n",
            )

        self.assertIn(
            "Rename table has failed: there is already a table named 'second'",
            output,
        )

    def test_primary_key_becomes_not_null_in_explain(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "\n".join(
                    [
                        "create table auto_pk (id int, primary key (id));",
                        "explain auto_pk;",
                        "exit;",
                    ]
                )
                + "\n",
            )

        self.assertIn("id | int | N | PRI", output)

    def test_multiple_valid_queries_in_single_input(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "create table alpha (id int not null, primary key (id)); show tables; exit;\n",
            )

        self.assertIn("'alpha' table is created", output)
        self.assertIn("alpha", output)
        self.assertIn("1 row in set", output)


if __name__ == "__main__":
    unittest.main(verbosity=2)
