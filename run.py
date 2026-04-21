"""Project 1-1 runner.

Lark parser 기반으로 SQL subset을 파싱하고,
명세에 맞는 requested 메시지를 출력한다.
"""

from pathlib import Path

from lark import Lark, UnexpectedInput, ParseTree

PROMPT = "DB_2018-15042> "
LARK_FILE_PATH = Path("./grammar.lark")

# parse 결과에 따라 출력할 메시지들
QUERY_MESSAGE_MAP = {
    "create_table_query": "'CREATE TABLE' requested",
    "drop_table_query": "'DROP TABLE' requested",
    "explain_query": "'EXPLAIN' requested",
    "describe_query": "'DESCRIBE' requested",
    "desc_query": "'DESC' requested",
    "show_tables_query": "'SHOW TABLES' requested",
    "insert_query": "'INSERT' requested",
    "delete_query": "'DELETE' requested",
    "select_query": "'SELECT' requested",
    "update_query": "'UPDATE' requested",
    "rename_table_query": "'RENAME TABLE' requested",
    "truncate_table_query": "'TRUNCATE TABLE' requested",
}


def init_parser() -> Lark:
    # grammar.lark를 읽어서 parser를 만든다.
    grammar = LARK_FILE_PATH.read_text(encoding="utf-8")
    return Lark(grammar, start="command", parser="lalr")


def split_queries(buffer: str) -> list[str]:
    # 세미콜론 기준으로 query를 분리한다.
    return [query.strip() for query in buffer.split(";") if query.strip()]


def get_statement_type(tree: ParseTree) -> str:
    # exit는 별도의 subtree가 아니라 command 아래 token으로 잡히므로 먼저 확인한다.
    # print(tree) 
    if tree.data == "command":
        for child in tree.children:
            if hasattr(child, "type") and child.type == "EXIT":
                return "exit"

    # subtree 타고 내려가며 가장 먼저 QUERY_MESSAGE_MAP에 있는 subtree rule이 statement type
    for subtree in tree.iter_subtrees_topdown():
        # print(subtree.data)
        if subtree.data in QUERY_MESSAGE_MAP:
            return subtree.data

    raise ValueError("주어지지 않은 Edge case")


def process_input(parser: Lark, text: str) -> bool:
    """입력 전체를 처리한다. exit가 나오면 True를 반환한다."""
    # query sequence가 들어올 수 있으므로 query를 하나씩 순서대로 처리한다.
    for query in split_queries(text):
        query_text = query if query.endswith(";") else query + ";"
        try:
            tree = parser.parse(query_text)
        except UnexpectedInput:
            # 중간 query에서 에러가 나면 그 이전 결과만 유지하고 종료
            print(f"{PROMPT}Syntax error")
            # print(parser.lex(query_text))
            return False

        stmt_type = get_statement_type(tree)
        if stmt_type == "exit":
            return True
        print(f"{PROMPT}{QUERY_MESSAGE_MAP[stmt_type]}")

    return False


def main() -> None:
    parser = init_parser()

    while True:
        first_line = input(PROMPT)

        # 입력의 끝이 세미콜론이 될 때까지 계속 받아서 여러 줄 입력도 처리
        buffer = first_line
        while not buffer.strip().endswith(";"):
            next_line = input()
            buffer += " " + next_line

        is_exit = process_input(parser, buffer)
        if is_exit:
            break


if __name__ == "__main__":
    main()
