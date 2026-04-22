"""Project 1-2 runner.

Implements a small DBMS on top of LMDB using the provided Lark grammar.
The grammar is intentionally kept close to project 1-1; runtime validation
narrows execution down to the subset required by project 1-2.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import lmdb
from lark import Lark, ParseTree, Token, Tree, UnexpectedInput

PROMPT = "DB_2018-15042> "
LARK_FILE_PATH = Path("./grammar.lark")
DB_FILENAME = "myDB.mdb"
MAP_SIZE = 10 ** 9
LINE_WIDTH = 65
RESERVED_KEYWORDS = {
    "and",
    "as",
    "char",
    "create",
    "date",
    "delete",
    "desc",
    "describe",
    "drop",
    "exit",
    "explain",
    "foreign",
    "from",
    "insert",
    "int",
    "into",
    "is",
    "key",
    "limit",
    "not",
    "null",
    "offset",
    "or",
    "primary",
    "references",
    "rename",
    "select",
    "set",
    "show",
    "table",
    "tables",
    "to",
    "truncate",
    "update",
    "values",
    "where",
}


@dataclass
class ColumnSchema:
    name: str
    type_name: str
    length: int | None
    nullable: bool


@dataclass
class ForeignKeySchema:
    columns: list[str]
    ref_table: str
    ref_columns: list[str]


@dataclass
class TableSchema:
    name: str
    columns: list[ColumnSchema]
    primary_key: list[str]
    foreign_keys: list[ForeignKeySchema]


class DBError(Exception):
    """Base class for requested DB messages."""


class DuplicateColumnDefError(DBError):
    pass


class DuplicatePrimaryKeyDefError(DBError):
    pass


class ReferenceTypeError(DBError):
    pass


class ReferenceNonPrimaryKeyError(DBError):
    pass


class ReferenceExistenceError(DBError):
    pass


class PrimaryKeyColumnDefError(DBError):
    def __init__(self, column_name: str) -> None:
        self.column_name = column_name


class ForeignKeyColumnDefError(DBError):
    def __init__(self, column_name: str) -> None:
        self.column_name = column_name


class TableExistenceError(DBError):
    pass


class CharLengthError(DBError):
    pass


class NoSuchTableError(DBError):
    def __init__(self, command_name: str) -> None:
        self.command_name = command_name


class DropReferencedTableError(DBError):
    def __init__(self, table_name: str) -> None:
        self.table_name = table_name


class SelectTableExistenceError(DBError):
    def __init__(self, table_name: str) -> None:
        self.table_name = table_name


class RenameAlreadyExistError(DBError):
    def __init__(self, new_table_name: str) -> None:
        self.new_table_name = new_table_name


class TruncateReferencedTableError(DBError):
    def __init__(self, table_name: str) -> None:
        self.table_name = table_name


def init_parser() -> Lark:
    # grammar.lark를 읽어서 parser를 만든다.
    grammar = LARK_FILE_PATH.read_text(encoding="utf-8")
    return Lark(grammar, start="command", parser="lalr")


def get_db_path() -> Path:
    # DB 파일은 프로젝트 폴더 바로 아래에 둔다.
    return Path(__file__).resolve().parent / DB_FILENAME


def open_env() -> lmdb.Environment:
    # LMDB를 단일 파일 모드로 연다.
    db_path = get_db_path()
    return lmdb.open(str(db_path), map_size=MAP_SIZE, subdir=False, create=True)


def encode_key(key: str) -> bytes:
    return key.encode("utf-8")


def loads_json(raw: bytes | None) -> Any:
    # LMDB에는 bytes로 저장되므로, 꺼낼 때는 JSON으로 복원해서 사용한다.
    if raw is None:
        return None
    return json.loads(raw.decode("utf-8"))


def dumps_json(value: Any) -> bytes:
    # 스키마와 row는 모두 JSON으로 직렬화해 저장한다.
    return json.dumps(value, separators=(",", ":")).encode("utf-8")


def table_schema_key(table_name: str) -> str:
    return f"table:{table_name}:schema"


def table_row_prefix(table_name: str) -> str:
    return f"table:{table_name}:row:"


def table_row_key(table_name: str, row_id: int) -> str:
    return f"{table_row_prefix(table_name)}{row_id:020d}"


def table_next_row_id_key(table_name: str) -> str:
    return f"table:{table_name}:next_row_id"


def normalize_identifier(name: str) -> str:
    return name.lower()


def validate_identifier(name: str) -> str:
    # 식별자는 소문자로 통일하고, 식별자로 예약어가 사용되는 경우를 필터링한다.
    normalized = normalize_identifier(name)
    if normalized in RESERVED_KEYWORDS:
        raise ValueError("예약어는 식별자로 사용되면 안 됨!")
    return normalized


def strip_quotes(raw: str) -> str:
    return raw[1:-1]


def format_message(error: Exception) -> str:
    if isinstance(error, DuplicateColumnDefError):
        return "Create table has failed: column definition is duplicated"
    if isinstance(error, DuplicatePrimaryKeyDefError):
        return "Create table has failed: primary key definition is duplicated"
    if isinstance(error, ReferenceTypeError):
        return "Create table has failed: foreign key references wrong type"
    if isinstance(error, ReferenceNonPrimaryKeyError):
        return "Create table has failed: foreign key references non primary key column"
    if isinstance(error, ReferenceExistenceError):
        return "Create table has failed: foreign key references non existing table or column"
    if isinstance(error, PrimaryKeyColumnDefError):
        return (
            "Create table has failed: cannot define non-existing column "
            f"'{error.column_name}' as primary key"
        )
    if isinstance(error, ForeignKeyColumnDefError):
        return (
            "Create table has failed: cannot define non-existing column "
            f"'{error.column_name}' as foreign key"
        )
    if isinstance(error, TableExistenceError):
        return "Create table has failed: table with the same name already exists"
    if isinstance(error, CharLengthError):
        return "Char length should be over 0"
    if isinstance(error, NoSuchTableError):
        return f"{error.command_name} has failed: no such table"
    if isinstance(error, DropReferencedTableError):
        return f"Drop table has failed: '{error.table_name}' is referenced by another table"
    if isinstance(error, SelectTableExistenceError):
        return f"Select has failed: '{error.table_name}' does not exist"
    if isinstance(error, RenameAlreadyExistError):
        return (
            "Rename table has failed: there is already a table named "
            f"'{error.new_table_name}'"
        )
    if isinstance(error, TruncateReferencedTableError):
        return (
            f"Truncate table has failed: '{error.table_name}' is referenced by another table"
        )
    raise TypeError(f"Unsupported error type: {type(error)!r}")


def print_prompt_message(message: str) -> None:
    print(f"{PROMPT}{message}")


def split_queries(buffer: str) -> list[str]:
    # 세미콜론 기준으로 query를 분리한다.
    return [query.strip() for query in buffer.split(";") if query.strip()]


def get_query_tree(tree: ParseTree) -> Tree:
    # command tree 아래에서 실제 query subtree만 꺼낸다.
    for subtree in tree.iter_subtrees_topdown():
        if subtree.data == "query":
            child = subtree.children[0]
            if isinstance(child, Tree):
                return child
    raise ValueError("No query tree found")


def find_first_token(tree: Tree, token_type: str) -> Token | None:
    # 필요한 token을 subtree 전체에서 재귀적으로 탐색한다.
    for child in tree.children:
        if isinstance(child, Token) and child.type == token_type:
            return child
        if isinstance(child, Tree):
            found = find_first_token(child, token_type)
            if found is not None:
                return found
    return None


def get_named_child(tree: Tree, data_name: str) -> Tree:
    # 자주 꺼내 쓰는 named subtree를 헬퍼로 분리한다.
    for child in tree.children:
        if isinstance(child, Tree) and child.data == data_name:
            return child
    raise ValueError(f"Missing child tree: {data_name}")


def get_identifier_from_tree(tree: Tree) -> str:
    token = find_first_token(tree, "IDENTIFIER")
    if token is None:
        raise ValueError("Missing identifier")
    return validate_identifier(token.value)


def get_table_name(tree: Tree) -> str:
    return get_identifier_from_tree(get_named_child(tree, "table_name"))


def get_column_names(list_tree: Tree) -> list[str]:
    names: list[str] = []
    for subtree in list_tree.children:
        if isinstance(subtree, Tree) and subtree.data == "column_name":
            token = find_first_token(subtree, "IDENTIFIER")
            if token is None:
                raise ValueError("Missing column identifier")
            names.append(validate_identifier(token.value))
    return names


def parse_data_type(data_type_tree: Tree) -> tuple[str, int | None]:
    # grammar 상의 data_type subtree를 내부 metadata 표현으로 변환한다.
    tokens = [child for child in data_type_tree.children if isinstance(child, Token)]
    if not tokens:
        raise ValueError("Malformed data type")
    if tokens[0].type == "TYPE_INT":
        return "int", None
    if tokens[0].type == "TYPE_DATE":
        return "date", None
    if tokens[0].type == "TYPE_CHAR":
        length_token = next(token for token in tokens if token.type == "INT")
        return "char", int(length_token.value)
    raise ValueError("Unsupported data type token")


def format_type(column: ColumnSchema) -> str:
    if column.type_name == "char":
        return f"char({column.length})"
    return column.type_name


def schema_from_dict(data: dict[str, Any]) -> TableSchema:
    # LMDB에서 읽어온 dict를 다시 dataclass 기반 스키마 객체로 복원한다.
    return TableSchema(
        name=data["name"],
        columns=[ColumnSchema(**column) for column in data["columns"]],
        primary_key=list(data["primary_key"]),
        foreign_keys=[ForeignKeySchema(**fk) for fk in data["foreign_keys"]],
    )


class Database:
    def __init__(self, env: lmdb.Environment) -> None:
        self.env = env

    def table_exists(self, table_name: str) -> bool:
        with self.env.begin() as txn:
            return txn.get(encode_key(table_schema_key(table_name))) is not None

    def list_table_names(self) -> list[str]:
        names: list[str] = []
        with self.env.begin() as txn:
            cursor = txn.cursor()
            # schema key만 훑어 현재 저장된 테이블 목록을 만든다.
            if cursor.set_range(encode_key("table:")):
                for key, _ in cursor:
                    decoded = key.decode("utf-8")
                    if not decoded.startswith("table:"):
                        break
                    if decoded.endswith(":schema"):
                        names.append(decoded.split(":")[1])
        return sorted(names)

    def get_schema(self, table_name: str) -> TableSchema | None:
        with self.env.begin() as txn:
            raw = txn.get(encode_key(table_schema_key(table_name)))
        if raw is None:
            return None
        return schema_from_dict(loads_json(raw))

    def put_schema(self, schema: TableSchema) -> None:
        # 테이블 생성 시 schema와 next_row_id를 함께 초기화한다.
        with self.env.begin(write=True) as txn:
            txn.put(encode_key(table_schema_key(schema.name)), dumps_json(asdict(schema)))
            txn.put(encode_key(table_next_row_id_key(schema.name)), dumps_json(1))

    def delete_table(self, table_name: str) -> None:
        # 테이블 삭제 시 schema, row metadata, 실제 row를 모두 제거한다.
        with self.env.begin(write=True) as txn:
            txn.delete(encode_key(table_schema_key(table_name)))
            txn.delete(encode_key(table_next_row_id_key(table_name)))
            self._delete_rows_in_txn(txn, table_name)

    def truncate_table(self, table_name: str) -> None:
        # truncate는 schema를 유지하고 row만 비운 뒤 row id를 초기화한다.
        with self.env.begin(write=True) as txn:
            self._delete_rows_in_txn(txn, table_name)
            txn.put(encode_key(table_next_row_id_key(table_name)), dumps_json(1))

    def insert_row(self, table_name: str, row: dict[str, Any]) -> None:
        # row는 순차 row id를 key에 붙여 저장한다.
        with self.env.begin(write=True) as txn:
            next_row_id = loads_json(txn.get(encode_key(table_next_row_id_key(table_name)))) or 1
            txn.put(encode_key(table_row_key(table_name, next_row_id)), dumps_json(row))
            txn.put(encode_key(table_next_row_id_key(table_name)), dumps_json(next_row_id + 1))

    def get_rows(self, table_name: str) -> list[dict[str, Any]]:
        prefix = table_row_prefix(table_name)
        rows: list[dict[str, Any]] = []
        with self.env.begin() as txn:
            cursor = txn.cursor()
            # row key prefix를 기준으로 현재 테이블 row만 연속해서 읽는다.
            if cursor.set_range(encode_key(prefix)):
                for key, value in cursor:
                    decoded = key.decode("utf-8")
                    if not decoded.startswith(prefix):
                        break
                    rows.append(loads_json(value))
        return rows

    def rename_table(self, old_name: str, new_name: str) -> None:
        # 이름 변경 전에 기존 schema/row를 모두 메모리로 읽어 재구성한다.
        schemas = [self.get_schema(name) for name in self.list_table_names()]
        rows = self.get_rows(old_name)
        old_schema = self.get_schema(old_name)
        if old_schema is None:
            return

        updated_schemas: list[TableSchema] = []
        for schema in schemas:
            if schema is None:
                continue
            new_fk_list: list[ForeignKeySchema] = []
            # 다른 테이블의 FK가 가리키는 이름도 함께 바꿔야 한다.
            for fk in schema.foreign_keys:
                if fk.ref_table == old_name:
                    new_fk_list.append(
                        ForeignKeySchema(
                            columns=list(fk.columns),
                            ref_table=new_name,
                            ref_columns=list(fk.ref_columns),
                        )
                    )
                else:
                    new_fk_list.append(fk)
            # 대상 테이블은 schema key 자체를 새 이름으로 다시 저장한다.
            if schema.name == old_name:
                updated_schemas.append(
                    TableSchema(
                        name=new_name,
                        columns=schema.columns,
                        primary_key=schema.primary_key,
                        foreign_keys=new_fk_list,
                    )
                )
            else:
                updated_schemas.append(
                    TableSchema(
                        name=schema.name,
                        columns=schema.columns,
                        primary_key=schema.primary_key,
                        foreign_keys=new_fk_list,
                    )
                )

        with self.env.begin(write=True) as txn:
            # 기존 키들을 지운 뒤, 갱신된 schema와 row를 새 이름 기준으로 다시 기록한다.
            self._delete_rows_in_txn(txn, old_name)
            txn.delete(encode_key(table_schema_key(old_name)))
            txn.delete(encode_key(table_next_row_id_key(old_name)))
            for schema in updated_schemas:
                txn.put(encode_key(table_schema_key(schema.name)), dumps_json(asdict(schema)))
            next_row_id = len(rows) + 1
            txn.put(encode_key(table_next_row_id_key(new_name)), dumps_json(next_row_id))
            for index, row in enumerate(rows, start=1):
                txn.put(encode_key(table_row_key(new_name, index)), dumps_json(row))

    def _delete_rows_in_txn(self, txn: lmdb.Transaction, table_name: str) -> None:
        prefix = table_row_prefix(table_name)
        cursor = txn.cursor()
        keys_to_delete: list[bytes] = []
        # 순회 중 cursor를 바로 지우지 않기 위해 key를 먼저 수집한다.
        if cursor.set_range(encode_key(prefix)):
            for key, _ in cursor:
                decoded = key.decode("utf-8")
                if not decoded.startswith(prefix):
                    break
                keys_to_delete.append(key)
        for key in keys_to_delete:
            txn.delete(key)


def is_not_null_column(column_definition: Tree) -> bool:
    return any(isinstance(child, Token) and child.type == "NOT" for child in column_definition.children)


def extract_create_schema(tree: Tree) -> TableSchema:
    # CREATE TABLE parse tree를 내부 스키마 표현으로 변환한다.
    table_name = get_table_name(tree)
    table_elements = next(child for child in tree.children if isinstance(child, Tree) and child.data == "table_element_list")

    columns: list[ColumnSchema] = []
    primary_key: list[str] = []
    foreign_keys: list[ForeignKeySchema] = []
    seen_columns: set[str] = set()
    primary_key_defined = False

    for element in table_elements.children:
        if not isinstance(element, Tree) or element.data != "table_element":
            continue
        node = element.children[0]
        if node.data == "column_definition":
            # 컬럼 정의와 제약 정의를 한 번의 순회에서 모은다.
            column_name = get_identifier_from_tree(get_named_child(node, "column_name"))
            if column_name in seen_columns:
                raise DuplicateColumnDefError()
            type_tree = next(child for child in node.children if isinstance(child, Tree) and child.data == "data_type")
            type_name, length = parse_data_type(type_tree)
            if type_name == "char" and (length is None or length < 1):
                raise CharLengthError()
            columns.append(
                ColumnSchema(
                    name=column_name,
                    type_name=type_name,
                    length=length,
                    nullable=not is_not_null_column(node),
                )
            )
            seen_columns.add(column_name)
            continue

        constraint = node.children[0]
        if constraint.data == "primary_key_constraint":
            # 과제 스펙상 PK 정의는 한 번만 허용한다.
            if primary_key_defined:
                raise DuplicatePrimaryKeyDefError()
            pk_list_tree = next(child for child in constraint.children if isinstance(child, Tree) and child.data == "column_name_list")
            primary_key = get_column_names(pk_list_tree)
            primary_key_defined = True
            continue

        # FK는 로컬 컬럼 목록, 참조 테이블, 참조 컬럼 목록을 그대로 보존한다.
        fk_lists = [child for child in constraint.children if isinstance(child, Tree) and child.data == "column_name_list"]
        ref_table = get_table_name(constraint)
        foreign_keys.append(
            ForeignKeySchema(
                columns=get_column_names(fk_lists[0]),
                ref_table=ref_table,
                ref_columns=get_column_names(fk_lists[1]),
            )
        )

    schema = TableSchema(name=table_name, columns=columns, primary_key=primary_key, foreign_keys=foreign_keys)
    # 스키마 내부 정합성을 먼저 맞춘 뒤, 다른 테이블과의 참조 검증은 별도로 수행한다.
    validate_schema_constraints(schema)
    apply_primary_key_nullability(schema)
    return schema


def validate_schema_constraints(schema: TableSchema) -> None:
    # PK/FK가 실제 정의된 컬럼만 참조하는지 먼저 확인한다.
    column_names = {column.name for column in schema.columns}
    for pk_column in schema.primary_key:
        if pk_column not in column_names:
            raise PrimaryKeyColumnDefError(pk_column)

    for fk in schema.foreign_keys:
        for column_name in fk.columns:
            if column_name not in column_names:
                raise ForeignKeyColumnDefError(column_name)


def apply_primary_key_nullability(schema: TableSchema) -> None:
    # PK 컬럼은 명시 여부와 상관없이 null을 허용하지 않도록 덮어쓴다.
    pk_set = set(schema.primary_key)
    for column in schema.columns:
        if column.name in pk_set:
            column.nullable = False


def validate_references(database: Database, schema: TableSchema) -> None:
    # FK가 실제 기존 테이블의 PK를 정확한 순서와 타입으로 참조하는지 검사한다.
    column_map = {column.name: column for column in schema.columns}
    for fk in schema.foreign_keys:
        # FK 로컬 컬럼 수와 참조 컬럼 수는 먼저 맞아야 한다.
        if len(fk.columns) != len(fk.ref_columns):
            raise ReferenceTypeError()

        ref_schema = database.get_schema(fk.ref_table)
        if ref_schema is None:
            raise ReferenceExistenceError()

        ref_column_map = {column.name: column for column in ref_schema.columns}
        for ref_column in fk.ref_columns:
            if ref_column not in ref_column_map:
                raise ReferenceExistenceError()
        # 참조 컬럼은 PK 정의와 정확히 일치해야 한다.
        if fk.ref_columns != ref_schema.primary_key:
            raise ReferenceNonPrimaryKeyError()

        # 각 컬럼 쌍에 대해 타입과 char 길이까지 정확히 일치해야 한다.
        for local_column, ref_column in zip(fk.columns, fk.ref_columns):
            local_meta = column_map.get(local_column)
            ref_meta = ref_column_map.get(ref_column)
            if local_meta is None or ref_meta is None:
                raise ReferenceExistenceError()
            if local_meta.type_name != ref_meta.type_name:
                raise ReferenceTypeError()
            if local_meta.type_name == "char" and local_meta.length != ref_meta.length:
                raise ReferenceTypeError()


def get_referencing_tables(database: Database, table_name: str) -> list[str]:
    # DROP/TRUNCATE 전에 현재 테이블을 참조 중인 다른 테이블이 있는지 찾는다.
    referencing_tables: list[str] = []
    for name in database.list_table_names():
        schema = database.get_schema(name)
        if schema is None:
            continue
        for fk in schema.foreign_keys:
            if fk.ref_table == table_name:
                referencing_tables.append(name)
                break
    return referencing_tables


def token_to_value(token: Token, expected_type: str | None = None) -> Any:
    # parser token을 내부 row 값으로 바꾸고, char 컬럼의 숫자 입력은 문자열로 맞춘다.
    if token.type == "INT":
        value = int(token.value)
        if expected_type == "char":
            return str(value)
        return value
    if token.type == "STR":
        return strip_quotes(token.value)
    if token.type == "DATE":
        return token.value
    raise ValueError(f"Unsupported literal token: {token.type}")


def extract_insert_payload(tree: Tree) -> tuple[str, list[str] | None, list[Token]]:
    # INSERT문에서 대상 테이블, 컬럼 목록, 리터럴 토큰 목록을 분리해서 뽑는다.
    table_name = get_table_name(tree)
    column_list: list[str] | None = None
    value_tokens: list[Token] = []

    for child in tree.children:
        if isinstance(child, Tree) and child.data == "insert_column_list":
            column_list_tree = next(grand for grand in child.children if isinstance(grand, Tree) and grand.data == "column_name_list")
            column_list = get_column_names(column_list_tree)
        if isinstance(child, Tree) and child.data == "value_list":
            for grand in child.children:
                if isinstance(grand, Tree) and grand.data == "comparable_value":
                    token = next(token for token in grand.children if isinstance(token, Token))
                    value_tokens.append(token)
    return table_name, column_list, value_tokens


def build_row(schema: TableSchema, column_names: list[str] | None, value_tokens: list[Token]) -> dict[str, Any]:
    # INSERT 입력을 스키마 순서의 row dict로 정규화한다.
    ordered_columns = [column.name for column in schema.columns]
    values_by_name: dict[str, Any] = {}

    if column_names is None:
        # 컬럼 목록이 없으면 테이블의 전체 컬럼 순서를 그대로 따른다.
        if len(value_tokens) != len(schema.columns):
            raise ValueError("Invalid value count")
        target_columns = ordered_columns
    else:
        # 컬럼 목록이 있으면 지정된 컬럼에만 값을 매핑한다.
        if len(column_names) != len(value_tokens):
            raise ValueError("Invalid value count")
        target_columns = column_names

    column_map = {column.name: column for column in schema.columns}
    for column_name, token in zip(target_columns, value_tokens):
        column = column_map[column_name]
        raw_value = token_to_value(token, expected_type=column.type_name)
        # 과제에서 요구하는 타입 범위만 검사하고, char는 길이에 맞게 잘라 저장한다.
        if column.type_name == "int":
            if not isinstance(raw_value, int):
                raise ValueError("Type mismatch")
        elif column.type_name == "char":
            if not isinstance(raw_value, str):
                raise ValueError("Type mismatch")
            if column.length is not None:
                raw_value = raw_value[: column.length]
        elif column.type_name == "date":
            if not isinstance(raw_value, str):
                raise ValueError("Type mismatch")
        values_by_name[column_name] = raw_value

    row: dict[str, Any] = {}
    for column in schema.columns:
        # 명시되지 않은 nullable 컬럼은 null로 채운다.
        if column.name in values_by_name:
            row[column.name] = values_by_name[column.name]
            continue
        if column.nullable:
            row[column.name] = None
            continue
        raise ValueError("Missing non-null column")
    return row


def extract_select_table_name(tree: Tree) -> str:
    extra_query_parts = [
        child
        for child in tree.children
        if isinstance(child, Tree) and child.data in {"limit_clause", "offset_clause"}
    ]
    if extra_query_parts:
        raise ValueError("Limit/offset is not supported")

    select_list = next(child for child in tree.children if isinstance(child, Tree) and child.data == "select_list")
    if select_list.children:
        raise ValueError("Only select * is supported")
    table_expression = next(child for child in tree.children if isinstance(child, Tree) and child.data == "table_expression")
    if any(isinstance(child, Tree) and child.data == "where_clause" for child in table_expression.children):
        raise ValueError("Where is not supported")
    from_clause = next(child for child in table_expression.children if isinstance(child, Tree) and child.data == "from_clause")
    table_reference_list = next(child for child in from_clause.children if isinstance(child, Tree) and child.data == "table_reference_list")
    referred_tables = [child for child in table_reference_list.children if isinstance(child, Tree) and child.data == "referred_table"]
    if len(referred_tables) != 1:
        raise ValueError("Only single-table select is supported")
    referred = referred_tables[0]
    if any(isinstance(child, Token) and child.type == "AS" for child in referred.children):
        raise ValueError("Alias is not supported")
    return get_table_name(referred)


def format_rows_in_set(count: int) -> str:
    if count == 1:
        return "1 row in set"
    return f"{count} rows in set"


def print_explain(schema: TableSchema) -> None:
    # explain 계열은 컬럼 메타데이터를 표 형태로 출력한다.
    print("-" * LINE_WIDTH)
    print("column_name\t| type\t| null\t| key")
    for column in schema.columns:
        key_parts: list[str] = []
        if column.name in schema.primary_key:
            key_parts.append("PRI")
        if any(column.name in fk.columns for fk in schema.foreign_keys):
            key_parts.append("FOR")
        key_text = "/".join(key_parts)
        null_text = "Y" if column.nullable else "N"
        print(f"{column.name}\t| {format_type(column)}\t| {null_text}\t| {key_text}")
    print("-" * LINE_WIDTH)
    print(format_rows_in_set(len(schema.columns)))


def print_show_tables(table_names: list[str]) -> None:
    # show tables는 테이블 이름만 한 줄씩 출력한다.
    print("-" * LINE_WIDTH)
    for name in table_names:
        print(name)
    print("-" * LINE_WIDTH)
    print(format_rows_in_set(len(table_names)))


def print_select(schema: TableSchema, rows: list[dict[str, Any]]) -> None:
    # 저장된 row를 스키마 컬럼 순서대로 정렬해 출력한다.
    headers = [column.name.upper() for column in schema.columns]
    print("-" * LINE_WIDTH)
    print("\t| ".join(headers))
    for row in rows:
        values: list[str] = []
        for column in schema.columns:
            value = row.get(column.name)
            values.append("null" if value is None else str(value))
        print("\t| ".join(values))
    print("-" * LINE_WIDTH)
    print(format_rows_in_set(len(rows)))


def execute_statement(database: Database, tree: Tree) -> None:
    if tree.data == "create_table_query":
        # CREATE TABLE은 스키마 추출 -> 참조 검증 -> 저장 순서로 처리한다.
        schema = extract_create_schema(tree)
        if database.table_exists(schema.name):
            raise TableExistenceError()
        validate_references(database, schema)
        database.put_schema(schema)
        print_prompt_message(f"'{schema.name}' table is created")
        return

    if tree.data == "drop_table_query":
        # 다른 테이블이 참조 중이면 삭제를 막아야 한다.
        table_name = get_table_name(tree)
        if not database.table_exists(table_name):
            raise NoSuchTableError("Drop table")
        if get_referencing_tables(database, table_name):
            raise DropReferencedTableError(table_name)
        database.delete_table(table_name)
        print_prompt_message(f"'{table_name}' table is dropped")
        return

    if tree.data in {"explain_query", "describe_query", "desc_query"}:
        # EXPLAIN/DESCRIBE/DESC는 같은 출력 함수를 공유한다.
        table_name = get_table_name(tree)
        schema = database.get_schema(table_name)
        if schema is None:
            command_name = {
                "explain_query": "Explain",
                "describe_query": "Describe",
                "desc_query": "Desc",
            }[tree.data]
            raise NoSuchTableError(command_name)
        print_explain(schema)
        return

    if tree.data == "show_tables_query":
        print_show_tables(database.list_table_names())
        return

    if tree.data == "rename_table_query":
        # rename 시에는 대상 테이블명뿐 아니라 다른 테이블 FK의 ref_table도 같이 갱신한다.
        rename_items = [child for child in tree.children if isinstance(child, Tree) and child.data == "rename_item"]
        if len(rename_items) != 1:
            raise ValueError("Only single rename is supported")
        item = rename_items[0]
        names = [
            normalize_identifier(token.value)
            for token in item.scan_values(lambda node: isinstance(node, Token) and node.type == "IDENTIFIER")
        ]
        old_name, new_name = names
        if not database.table_exists(old_name):
            raise NoSuchTableError("Rename table")
        if database.table_exists(new_name):
            raise RenameAlreadyExistError(new_name)
        database.rename_table(old_name, new_name)
        print_prompt_message(f"'{new_name}' is renamed")
        return

    if tree.data == "truncate_table_query":
        # 참조 중인 테이블이면 truncate할 수 없다.
        table_name = get_table_name(tree)
        if not database.table_exists(table_name):
            raise NoSuchTableError("Truncate table")
        if get_referencing_tables(database, table_name):
            raise TruncateReferencedTableError(table_name)
        database.truncate_table(table_name)
        print_prompt_message(f"'{table_name}' is truncated")
        return

    if tree.data == "insert_query":
        # INSERT는 대상 컬럼 검증 후 row를 구성해서 그대로 저장한다.
        table_name, column_list, value_tokens = extract_insert_payload(tree)
        schema = database.get_schema(table_name)
        if schema is None:
            raise NoSuchTableError("Insert")
        if column_list is not None:
            known_columns = {column.name for column in schema.columns}
            for column_name in column_list:
                if column_name not in known_columns:
                    raise ValueError("Unknown insert column")
        row = build_row(schema, column_list, value_tokens)
        database.insert_row(table_name, row)
        print_prompt_message("The row is inserted")
        return

    if tree.data == "select_query":
        table_name = extract_select_table_name(tree)
        schema = database.get_schema(table_name)
        if schema is None:
            raise SelectTableExistenceError(table_name)
        print_select(schema, database.get_rows(table_name))
        return

    raise ValueError(f"Unsupported statement type: {tree.data}")


def process_input(parser: Lark, database: Database, text: str) -> bool:
    """입력 전체를 처리한다. exit가 나오면 True를 반환한다."""

    # query sequence가 들어올 수 있으므로 query를 하나씩 순서대로 처리한다.
    for query in split_queries(text):
        query_text = query if query.endswith(";") else query + ";"
        try:
            # EXIT인 경우 True를 반환하고, 그 외의 경우에는 execute_statement에서 동작하도록 Query Tree를 넘긴다.
            tree = parser.parse(query_text)
            if any(isinstance(child, Token) and child.type == "EXIT" for child in tree.children):
                return True
            query_tree = get_query_tree(tree)
            # print(query_tree.pretty())
            execute_statement(database, query_tree)
        except UnexpectedInput:
            # parse 단계에서 실패한 경우는 바로 Syntax error로 처리한다.
            print_prompt_message("Syntax error")
            return False
        except DBError as error:
            # 과제에서 요구하는 에러 메시지는 DBError 계열로 구분해 출력한다.
            print_prompt_message(format_message(error))
        except Exception:
            # 지원하지 않는 구문이나 내부 검증 실패도 동일하게 Syntax error로 본다.
            print_prompt_message("Syntax error")
            return False
    return False


def main() -> None:
    parser = init_parser()
    env = open_env()
    database = Database(env)

    try:
        while True:
            first_line = input(PROMPT)

            # 입력의 끝이 세미콜론이 될 때까지 계속 받아서 여러 줄 입력도 처리
            buffer = first_line
            while not buffer.strip().endswith(";"):
                next_line = input()
                buffer += " " + next_line

            is_exit = process_input(parser, database, buffer)
            if is_exit:
                break
    finally:
        env.close()


if __name__ == "__main__":
    main()
