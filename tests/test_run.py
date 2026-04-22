from __future__ import annotations

import os
import pty
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
RUN_PYTHON = ["uv", "run", "python"]
PROMPT = "DB_2018-15042> "
LINE = "-" * 65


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
    return result.stdout.replace("\r\n", "\n")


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
    return output.decode(errors="replace").replace("\r\n", "\n")


class Project12CLITest(unittest.TestCase):
    maxDiff = None

    def assert_prompt_message(self, output: str, message: str) -> None:
        self.assertIn(f"{PROMPT}{message}", output)

    def assert_unprompted_line(self, output: str, line: str) -> None:
        self.assertIn(line, output)
        self.assertNotIn(f"{PROMPT}{line}", output)

    def assert_table_line(self, output: str, expected_line: str) -> None:
        expected_parts = [part.strip() for part in expected_line.split("|")]
        for line in output.splitlines():
            if "|" not in line:
                continue
            actual_parts = [part.strip() for part in line.split("|")]
            if actual_parts == expected_parts:
                return
        self.fail(f"Did not find table line matching: {expected_line!r}")

    # Spec checklist
    # Common-1: schema must persist across reruns
    def test_spec_common_schema_persists_across_runs(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            first = run_program(
                workspace,
                "create table persist_me (id int not null, primary key (id));\nexit;\n",
            )
            second = run_program(
                workspace,
                "show tables;\nexit;\n",
            )
        self.assertIn("'persist_me' table is created", first)
        self.assertIn("persist_me", second)

    # Common-2: message outputs must be prompt-prefixed
    def test_spec_common_message_outputs_are_prompt_prefixed(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program_interactive(
                workspace,
                "drop table missing;\nselect * from missing;\nexit;\n",
            )
        self.assert_prompt_message(output, "Drop table has failed: no such table")
        self.assert_prompt_message(output, "Select has failed: 'missing' does not exist")

    # Common-3: result blocks must not be prompt-prefixed
    def test_spec_common_result_blocks_are_not_prompt_prefixed(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program_interactive(
                workspace,
                "create table alpha (id int);\nshow tables;\nexit;\n",
            )
        self.assert_unprompted_line(output, "alpha")
        self.assertIn(f"{PROMPT}{LINE}", output)
        self.assertNotIn(f"{PROMPT}alpha", output)
        self.assertNotIn(f"{PROMPT}1 row in set", output)

    # Common-4: syntax error should stop following queries in same input
    def test_spec_common_syntax_error_stops_following_queries(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "create table alpha (id int not null, primary key (id)); select * from alpha where id = 1; show tables;\nexit;\n",
            )
        self.assertIn("'alpha' table is created", output)
        self.assertIn("Syntax error", output)
        self.assertNotIn("0 rows in set", output)

    # 2.1.1 CREATE TABLE-1
    def test_spec_create_success_message(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(workspace, "create table alpha (id int);\nexit;\n")
        self.assertIn("'alpha' table is created", output)

    # 2.1.1 CREATE TABLE-2
    def test_spec_create_duplicate_column_error(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(workspace, "create table dupcol (a int, a int);\nexit;\n")
        self.assertIn("Create table has failed: column definition is duplicated", output)

    # 2.1.1 CREATE TABLE-3
    def test_spec_create_duplicate_primary_key_error(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "create table duppk (a int, primary key (a), primary key (a));\nexit;\n",
            )
        self.assertIn("Create table has failed: primary key definition is duplicated", output)

    # 2.1.1 CREATE TABLE-4
    def test_spec_create_reference_type_error(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "\n".join(
                    [
                        "create table parent (id int not null, primary key (id));",
                        "create table wrongtype (a char(2), foreign key (a) references parent(id));",
                        "exit;",
                    ]
                )
                + "\n",
            )
        self.assertIn("Create table has failed: foreign key references wrong type", output)

    # 2.1.1 CREATE TABLE-4b
    def test_spec_create_char_length_mismatch_also_counts_as_reference_type_error(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "\n".join(
                    [
                        "create table parent (code char(2) not null, primary key (code));",
                        "create table wrongcharlen (a char(3), foreign key (a) references parent(code));",
                        "exit;",
                    ]
                )
                + "\n",
            )
        self.assertIn("Create table has failed: foreign key references wrong type", output)

    # 2.1.1 CREATE TABLE-4c
    def test_spec_create_composite_foreign_key_column_count_mismatch_counts_as_reference_type_error(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "\n".join(
                    [
                        "create table parent (a int not null, b int not null, primary key (a, b));",
                        "create table child (id int not null, fa int, primary key (id), foreign key (fa) references parent(a, b));",
                        "exit;",
                    ]
                )
                + "\n",
            )
        self.assertIn("Create table has failed: foreign key references wrong type", output)

    # 2.1.1 CREATE TABLE-5
    def test_spec_create_reference_non_primary_key_error(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "\n".join(
                    [
                        "create table comp (lefta int not null, leftb int not null, primary key (lefta, leftb));",
                        "create table nonpkref (a int, foreign key (a) references comp(lefta));",
                        "exit;",
                    ]
                )
                + "\n",
            )
        self.assertIn(
            "Create table has failed: foreign key references non primary key column",
            output,
        )

    # 2.1.1 CREATE TABLE-5b
    def test_spec_create_composite_primary_key_reference_succeeds_when_all_key_columns_match(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "\n".join(
                    [
                        "create table parent (a int not null, b int not null, primary key (a, b));",
                        "create table child (id int not null, fa int, fb int, primary key (id), foreign key (fa, fb) references parent(a, b));",
                        "explain child;",
                        "exit;",
                    ]
                )
                + "\n",
            )
        self.assertIn("'child' table is created", output)
        self.assert_table_line(output, "fa | int | Y | FOR")
        self.assert_table_line(output, "fb | int | Y | FOR")

    # 2.1.1 CREATE TABLE-5c
    def test_spec_create_composite_primary_key_reference_fails_when_one_column_type_differs(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "\n".join(
                    [
                        "create table parent (a int not null, b int not null, primary key (a, b));",
                        "create table child (id int not null, fa int, fb char(2), primary key (id), foreign key (fa, fb) references parent(a, b));",
                        "exit;",
                    ]
                )
                + "\n",
            )
        self.assertIn("Create table has failed: foreign key references wrong type", output)

    # 2.1.1 CREATE TABLE-5d
    def test_spec_create_composite_char_primary_key_reference_fails_when_char_length_differs(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "\n".join(
                    [
                        "create table parent (a char(2) not null, b char(3) not null, primary key (a, b));",
                        "create table child (id int not null, fa char(2), fb char(4), primary key (id), foreign key (fa, fb) references parent(a, b));",
                        "exit;",
                    ]
                )
                + "\n",
            )
        self.assertIn("Create table has failed: foreign key references wrong type", output)

    # 2.1.1 CREATE TABLE-5e
    def test_spec_create_composite_primary_key_reference_with_wrong_order_fails_as_non_primary_key_error(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "\n".join(
                    [
                        "create table parent (a int not null, b int not null, primary key (a, b));",
                        "create table child (id int not null, fa int, fb int, primary key (id), foreign key (fa, fb) references parent(b, a));",
                        "exit;",
                    ]
                )
                + "\n",
            )
        self.assertIn(
            "Create table has failed: foreign key references non primary key column",
            output,
        )

    # 2.1.1 CREATE TABLE-6
    def test_spec_create_reference_existence_error(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "create table missingtable (a int, foreign key (a) references ghost(id));\nexit;\n",
            )
        self.assertIn(
            "Create table has failed: foreign key references non existing table or column",
            output,
        )

    # 2.1.1 CREATE TABLE-6b
    def test_spec_create_reference_existing_table_but_missing_column_is_existence_error(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "\n".join(
                    [
                        "create table parent (id int not null, primary key (id));",
                        "create table child (pid int, foreign key (pid) references parent(missing));",
                        "exit;",
                    ]
                )
                + "\n",
            )
        self.assertIn(
            "Create table has failed: foreign key references non existing table or column",
            output,
        )

    # 2.1.1 CREATE TABLE-7
    def test_spec_create_primary_key_column_def_error(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(workspace, "create table badpkcol (a int, primary key (b));\nexit;\n")
        self.assertIn(
            "Create table has failed: cannot define non-existing column 'b' as primary key",
            output,
        )

    # 2.1.1 CREATE TABLE-8
    def test_spec_create_foreign_key_column_def_error(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "create table badfkcol (a int, foreign key (b) references parent(id));\nexit;\n",
            )
        self.assertIn(
            "Create table has failed: cannot define non-existing column 'b' as foreign key",
            output,
        )

    # 2.1.1 CREATE TABLE-9
    def test_spec_create_table_existence_error(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "create table CaseTable (id int);\ncreate table casetable (id int);\nexit;\n",
            )
        self.assertIn("Create table has failed: table with the same name already exists", output)

    # 2.1.1 CREATE TABLE-10
    def test_spec_create_char_length_error(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(workspace, "create table shortchar (a char(0));\nexit;\n")
        self.assertIn("Char length should be over 0", output)

    # 2.1.1 CREATE TABLE-11
    def test_spec_create_primary_key_becomes_not_null(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "create table auto_pk (id int, primary key (id));\nexplain auto_pk;\nexit;\n",
            )
        self.assert_table_line(output, "id | int | N | PRI")

    # 2.1.1 CREATE TABLE-12
    def test_spec_create_without_primary_key_is_allowed(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "create table nopk (id int, note char(2));\nexplain nopk;\nexit;\n",
            )
        self.assertIn("'nopk' table is created", output)
        self.assert_table_line(output, "id | int | Y |")

    # 2.1.1 CREATE TABLE-13
    def test_spec_create_nullable_column_can_be_foreign_key(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "\n".join(
                    [
                        "create table parent (id int not null, primary key (id));",
                        "create table child (id int, parent_id int, foreign key (parent_id) references parent(id));",
                        "explain child;",
                        "exit;",
                    ]
                )
                + "\n",
            )
        self.assert_table_line(output, "parent_id | int | Y | FOR")

    # 2.1.1 CREATE TABLE-14
    def test_spec_create_multiple_foreign_keys_are_allowed(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "\n".join(
                    [
                        "create table parent_a (id int not null, primary key (id));",
                        "create table parent_b (id int not null, primary key (id));",
                        "create table child (id int not null, aid int, bid int, primary key (id), foreign key (aid) references parent_a(id), foreign key (bid) references parent_b(id));",
                        "explain child;",
                        "exit;",
                    ]
                )
                + "\n",
            )
        self.assert_table_line(output, "aid | int | Y | FOR")
        self.assert_table_line(output, "bid | int | Y | FOR")

    # 2.1.1 CREATE TABLE-14b
    def test_spec_create_multiple_foreign_keys_fails_when_one_foreign_key_is_invalid(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "\n".join(
                    [
                        "create table parent_a (id int not null, primary key (id));",
                        "create table parent_b (code char(2) not null, primary key (code));",
                        "create table child (id int not null, aid int, bcode int, primary key (id), foreign key (aid) references parent_a(id), foreign key (bcode) references parent_b(code));",
                        "show tables;",
                        "exit;",
                    ]
                )
                + "\n",
            )
        self.assertIn("Create table has failed: foreign key references wrong type", output)
        self.assertNotIn("child\n", output)

    # 2.1.1 CREATE TABLE-15
    def test_spec_create_names_are_case_insensitive(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "create table MixedCase (ID int not null, Name char(2), primary key (ID));\ninsert into mixedcase (name, id) values (\"ab\", 1);\nselect * from MIXEDCASE;\nexit;\n",
            )
        self.assert_table_line(output, "1 | ab")

    # 2.1.1 CREATE TABLE-16
    def test_spec_create_table_name_cannot_be_reserved_keyword(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "create table select (id int);\nshow tables;\nexit;\n",
            )
        self.assertIn("Syntax error", output)
        self.assertIn("0 rows in set", output)

    # 2.1.1 CREATE TABLE-17
    def test_spec_create_column_name_cannot_be_reserved_keyword(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "create table alpha (where int);\nshow tables;\nexit;\n",
            )
        self.assertIn("Syntax error", output)
        self.assertIn("0 rows in set", output)

    # 2.1.2 DROP TABLE-1
    def test_spec_drop_success_message(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "create table alpha (id int);\ndrop table alpha;\nexit;\n",
            )
        self.assertIn("'alpha' table is dropped", output)

    # 2.1.2 DROP TABLE-2
    def test_spec_drop_no_such_table_message(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(workspace, "drop table missing;\nexit;\n")
        self.assertIn("Drop table has failed: no such table", output)

    # 2.1.2 DROP TABLE-3
    def test_spec_drop_referenced_table_error(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "\n".join(
                    [
                        "create table parent (id int not null, primary key (id));",
                        "create table child (id int not null, pid int, primary key (id), foreign key (pid) references parent(id));",
                        "drop table parent;",
                        "exit;",
                    ]
                )
                + "\n",
            )
        self.assertIn("Drop table has failed: 'parent' is referenced by another table", output)

    # 2.1.2 DROP TABLE-4
    def test_spec_drop_parent_after_referencing_child_removed(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "\n".join(
                    [
                        "create table parent (id int not null, primary key (id));",
                        "create table child (id int not null, pid int, primary key (id), foreign key (pid) references parent(id));",
                        "drop table child;",
                        "drop table parent;",
                        "show tables;",
                        "exit;",
                    ]
                )
                + "\n",
            )
        self.assertIn("'child' table is dropped", output)
        self.assertIn("'parent' table is dropped", output)
        self.assertIn("0 rows in set", output)

    # 2.1.3 EXPLAIN/DESCRIBE/DESC-1
    def test_spec_explain_outputs_table_info_shape(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "\n".join(
                    [
                        "create table parent (id int not null, primary key (id));",
                        "create table child (ref_id int, primary key (ref_id), foreign key (ref_id) references parent(id));",
                        "explain child;",
                        "exit;",
                    ]
                )
                + "\n",
            )
        self.assert_table_line(output, "column_name | type | null | key")
        self.assert_table_line(output, "ref_id | int | N | PRI/FOR")
        self.assertIn("1 row in set", output)

    # 2.1.3 EXPLAIN/DESCRIBE/DESC-2
    def test_spec_explain_no_such_table_message(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(workspace, "explain missing;\nexit;\n")
        self.assertIn("Explain has failed: no such table", output)

    # 2.1.3 EXPLAIN/DESCRIBE/DESC-3
    def test_spec_describe_matches_explain(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "create table sample (id int not null, note char(4), primary key (id));\ndescribe sample;\nexit;\n",
            )
        self.assert_table_line(output, "column_name | type | null | key")
        self.assert_table_line(output, "note | char(4) | Y |")

    # 2.1.3 EXPLAIN/DESCRIBE/DESC-4
    def test_spec_explain_reports_number_of_columns_as_row_count(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "create table sample (id int not null, note char(4), code char(2), primary key (id));\nexplain sample;\nexit;\n",
            )
        self.assertIn("3 rows in set", output)

    # 2.1.3 EXPLAIN/DESCRIBE/DESC-5
    def test_spec_describe_reports_number_of_columns_as_row_count(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "create table sample (id int not null, note char(4), code char(2), primary key (id));\ndescribe sample;\nexit;\n",
            )
        self.assertIn("3 rows in set", output)

    # 2.1.3 EXPLAIN/DESCRIBE/DESC-6
    def test_spec_desc_matches_explain(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "create table sample (id int not null, note char(4), primary key (id));\ndesc sample;\nexit;\n",
            )
        self.assert_table_line(output, "column_name | type | null | key")
        self.assert_table_line(output, "id | int | N | PRI")

    # 2.1.3 EXPLAIN/DESCRIBE/DESC-7
    def test_spec_desc_reports_number_of_columns_as_row_count(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "create table sample (id int not null, note char(4), code char(2), primary key (id));\ndesc sample;\nexit;\n",
            )
        self.assertIn("3 rows in set", output)

    # 2.1.3 EXPLAIN/DESCRIBE/DESC-8
    def test_spec_describe_no_such_table_message(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(workspace, "describe missing;\nexit;\n")
        self.assertIn("Describe has failed: no such table", output)

    # 2.1.3 EXPLAIN/DESCRIBE/DESC-9
    def test_spec_desc_no_such_table_message(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(workspace, "desc missing;\nexit;\n")
        self.assertIn("Desc has failed: no such table", output)

    # 2.1.4 SHOW TABLES-1
    def test_spec_show_tables_lists_all_tables_between_lines(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "create table alpha (id int);\ncreate table beta (id int);\nshow tables;\nexit;\n",
            )
        self.assertIn(LINE, output)
        self.assertIn("alpha", output)
        self.assertIn("beta", output)

    # 2.1.4 SHOW TABLES-2
    def test_spec_show_tables_reports_table_count(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "create table alpha (id int);\ncreate table beta (id int);\ncreate table gamma (id int);\nshow tables;\nexit;\n",
            )
        self.assertIn("3 rows in set", output)

    # 2.1.4 SHOW TABLES-3
    def test_spec_show_tables_single_table_reports_one_row_in_set(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "create table alpha (id int);\nshow tables;\nexit;\n",
            )
        self.assertIn("1 row in set", output)

    # 2.1.4 SHOW TABLES-4
    def test_spec_show_tables_empty_catalog_prints_zero_rows(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program_interactive(workspace, "show tables;\nexit;\n")
        self.assertIn("\n0 rows in set\n", output)
        self.assertGreaterEqual(output.count(LINE), 2)

    # 2.1.5 INSERT-1
    def test_spec_insert_success_message(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "create table alpha (id int not null, primary key (id));\ninsert into alpha values (1);\nexit;\n",
            )
        self.assertIn("The row is inserted", output)

    # 2.1.5 INSERT-2
    def test_spec_insert_char_is_truncated(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "create table alpha (id int not null, name char(3), primary key (id));\ninsert into alpha (name, id) values (\"abcdef\", 2);\nselect * from alpha;\nexit;\n",
            )
        self.assert_table_line(output, "2 | abc")

    # 2.1.5 INSERT-3
    def test_spec_insert_without_column_list_uses_schema_order(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "create table alpha (id int not null, note char(3), primary key (id));\ninsert into alpha values (7, \"xyz\");\nselect * from alpha;\nexit;\n",
            )
        self.assert_table_line(output, "7 | xyz")

    # 2.1.5 INSERT-4
    def test_spec_insert_with_column_list_sets_missing_nullable_columns_to_null(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "create table alpha (id int not null, note char(3), primary key (id));\ninsert into alpha (id) values (7);\nselect * from alpha;\nexit;\n",
            )
        self.assert_table_line(output, "7 | null")

    # 2.1.5 INSERT-5
    def test_spec_insert_no_such_table_message(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(workspace, "insert into missing values (1);\nexit;\n")
        self.assertIn("Insert has failed: no such table", output)

    # 2.1.6 SELECT-1
    def test_spec_select_outputs_header_in_uppercase(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "create table alpha (id int not null, note char(3), primary key (id));\nselect * from alpha;\nexit;\n",
            )
        self.assert_table_line(output, "ID | NOTE")

    # 2.1.6 SELECT-2
    def test_spec_select_one_row_reports_one_row_in_set(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "create table alpha (id int not null, primary key (id));\ninsert into alpha values (1);\nselect * from alpha;\nexit;\n",
            )
        self.assertIn("1 row in set", output)

    # 2.1.6 SELECT-3
    def test_spec_select_empty_table_reports_zero_rows_in_set(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "create table alpha (id int not null, note char(3), primary key (id));\nselect * from alpha;\nexit;\n",
            )
        self.assertIn("0 rows in set", output)

    # 2.1.6 SELECT-4
    def test_spec_select_multiple_rows_reports_many_rows_in_set(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "\n".join(
                    [
                        "create table alpha (id int not null, primary key (id));",
                        "insert into alpha values (1);",
                        "insert into alpha values (2);",
                        "insert into alpha values (3);",
                        "select * from alpha;",
                        "exit;",
                    ]
                )
                + "\n",
            )
        self.assertIn("3 rows in set", output)

    # 2.1.6 SELECT-5
    def test_spec_select_null_values_are_printed_as_null(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "create table alpha (id int not null, note char(3), primary key (id));\ninsert into alpha (id) values (1);\nselect * from alpha;\nexit;\n",
            )
        self.assert_table_line(output, "1 | null")

    # 2.1.6 SELECT-6
    def test_spec_select_no_such_table_message(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(workspace, "select * from missing;\nexit;\n")
        self.assertIn("Select has failed: 'missing' does not exist", output)

    # 2.1.7 RENAME-1
    def test_spec_rename_success_message(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "create table old_name (id int);\nrename table old_name to new_name;\nexit;\n",
            )
        self.assertIn("'new_name' is renamed", output)

    # 2.1.7 RENAME-2
    def test_spec_rename_no_such_table_message(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(workspace, "rename table missing to renamed;\nexit;\n")
        self.assertIn("Rename table has failed: no such table", output)

    # 2.1.7 RENAME-3
    def test_spec_rename_already_exists_error(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "create table first (id int);\ncreate table second (id int);\nrename table first to second;\nexit;\n",
            )
        self.assertIn(
            "Rename table has failed: there is already a table named 'second'",
            output,
        )

    # 2.1.7 RENAME-4
    def test_spec_rename_updates_reference_metadata(self) -> None:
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
                        "exit;",
                    ]
                )
                + "\n",
            )
        self.assertIn("Drop table has failed: 'guardian' is referenced by another table", output)

    # 2.1.8 TRUNCATE-1
    def test_spec_truncate_success_message(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "create table alpha (id int not null, primary key (id));\ntruncate table alpha;\nexit;\n",
            )
        self.assertIn("'alpha' is truncated", output)

    # 2.1.8 TRUNCATE-2
    def test_spec_truncate_no_such_table_message(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(workspace, "truncate table missing;\nexit;\n")
        self.assertIn("Truncate table has failed: no such table", output)

    # 2.1.8 TRUNCATE-3
    def test_spec_truncate_referenced_table_error(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "\n".join(
                    [
                        "create table parent (id int not null, primary key (id));",
                        "create table child (id int not null, pid int, primary key (id), foreign key (pid) references parent(id));",
                        "truncate table parent;",
                        "exit;",
                    ]
                )
                + "\n",
            )
        self.assertIn("Truncate table has failed: 'parent' is referenced by another table", output)

    # 2.1.8 TRUNCATE-4
    def test_spec_truncate_clears_rows(self) -> None:
        with prepare_workspace() as temp_dir:
            workspace = Path(temp_dir)
            output = run_program(
                workspace,
                "create table alpha (id int not null, primary key (id));\ninsert into alpha values (1);\ntruncate table alpha;\nselect * from alpha;\nexit;\n",
            )
        self.assertIn("0 rows in set", output)

    # Regression smoke
    def test_regression_multiple_valid_queries_in_single_input(self) -> None:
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
