# PRJ1-2 보고서

- 학번: 2018-15042
- 과제명: Project 1-2 DDL 및 Basic DML 구현
- 실행 환경: Python 3.12
- 사용 라이브러리: `lark`, `lmdb`

## 1. 버전 정보

- Python 버전: 3.12
- 사용한 외부 라이브러리:
  - `lark==1.3.1`
  - `lmdb==2.2.0`

## 2. 핵심 모듈 및 알고리즘 구현에 대한 설명

이번 과제에서는 Project 1-1에서 구현한 SQL 파서를 바탕으로, LMDB를 이용해 스키마와 데이터를 저장하는 간단한 DBMS를 구현하였다. 명세에서 요구한 `CREATE TABLE`, `DROP TABLE`, `EXPLAIN/DESCRIBE/DESC`, `SHOW TABLES`, `RENAME TABLE`, `TRUNCATE TABLE`, `INSERT`, `SELECT *` 구문을 처리하도록 구현하였다. `grammar.lark`는 Project 1-1의 파일을 유지하고, 실제 실행 범위는 `run.py`에서 Project 1-2 명세에 맞게 제한하는 방식으로 구현하였다.

### 2.1 저장 구조

LMDB 내부에는 테이블별 스키마와 row 데이터를 key prefix 기반으로 저장하였다. 예를 들어 스키마는 `table:{table_name}:schema`, 다음 row 번호는 `table:{table_name}:next_row_id`, 실제 row는 `table:{table_name}:row:{id}` 형식으로 저장하였다. 스키마와 row 모두 JSON 직렬화를 사용하여 저장하였으며, 프로그램을 종료한 뒤 다시 실행해도 LMDB 디렉터리에 정보가 남도록 구성하였다.

스키마는 `TableSchema`, `ColumnSchema`, `ForeignKeySchema` 세 가지 자료구조로 관리하였다. 컬럼 이름과 테이블 이름은 비교 시 대소문자를 구분하지 않도록 내부적으로 소문자로 정규화하였다. 이 방식으로 `SHOW TABLES`, `EXPLAIN`, `DROP`, `RENAME`, `TRUNCATE`에서 필요한 메타데이터 탐색을 단순하게 처리할 수 있었다.

### 2.2 CREATE TABLE 처리

`CREATE TABLE`에서는 먼저 컬럼 정의와 제약조건을 파싱 트리에서 추출하여 임시 스키마를 구성한 뒤, 명세에 맞는 검사를 순차적으로 수행하였다. 구체적으로는 다음과 같은 오류를 처리하였다.

- 중복 컬럼 정의
- primary key 중복 정의
- 존재하지 않는 컬럼을 primary key 또는 foreign key로 지정한 경우
- 이미 같은 이름의 테이블이 존재하는 경우
- `char(n)`에서 `n < 1`인 경우
- 존재하지 않는 테이블이나 컬럼을 foreign key가 참조하는 경우
- foreign key가 참조 대상 테이블의 primary key 전체를 참조하지 않는 경우
- foreign key와 참조 대상 컬럼의 타입이 다르거나, `char` 길이가 다른 경우

또한 명세에 따라 primary key에 포함된 컬럼은 자동으로 `not null`로 처리하였다.

### 2.3 스키마 조회 및 변경

`EXPLAIN`, `DESCRIBE`, `DESC`는 모두 동일한 출력 형식을 공유하도록 구현하였다. 각 컬럼에 대해 이름, 타입, null 허용 여부, key 정보를 출력하며, primary key와 foreign key에 동시에 포함되는 경우 `PRI/FOR` 형식으로 표시하였다.

`SHOW TABLES`는 저장된 모든 스키마 key를 순회하여 테이블 이름을 수집한 뒤, 점선 사이에 출력하도록 구현하였다. `DROP TABLE`과 `TRUNCATE TABLE`은 삭제 또는 비우기 전에 다른 테이블이 foreign key로 현재 테이블을 참조하는지 검사하여, 참조 중이면 명세에 정의된 오류 메시지를 출력하도록 하였다.

`RENAME TABLE`은 단순히 스키마 이름만 변경하는 것이 아니라, 기존 row key prefix를 새 이름으로 옮기고, 다른 테이블의 foreign key 메타데이터에서 참조 대상 테이블 이름도 함께 갱신하도록 구현하였다. 이 과정을 통해 rename 이후에도 참조 관계가 유지되도록 하였다.

### 2.4 INSERT 및 SELECT 처리

`INSERT`는 전체 컬럼에 대한 값 삽입과 column list를 지정하는 삽입을 모두 지원하도록 구현하였다. column list가 없는 경우에는 값 개수가 전체 컬럼 수와 같아야 하며, column list가 있는 경우에는 명시되지 않은 nullable 컬럼을 `null`로 채우도록 처리하였다. `char` 타입 값은 명세에 맞게 길이가 초과하면 에러를 내지 않고 잘라서 저장하였다.

이번 과제에서는 유효한 튜플만 삽입되는 상황을 가정하고 구현해도 된다고 명시되어 있으므로, foreign key 무결성 검사는 `INSERT` 시점에서 별도로 강화하지 않았다. 대신 테이블 존재 여부와 기본적인 컬럼 매핑, nullable 규칙을 기준으로 row를 구성하도록 구현하였다.

`SELECT`는 명세에 따라 predicate가 없는 `select * from table_name`만 지원하도록 구현하였다. `where`, `limit`, `offset`, alias, 다중 테이블 조회 등 Project 1-2 범위를 벗어나는 경우는 실행 단계에서 `Syntax error`로 처리하였다. 출력 시에는 컬럼명을 대문자로 출력하고, `null` 값은 문자열 `null`로 출력하도록 구현하였다.

### 2.5 입력 처리 및 에러 처리

입력은 Project 1-1과 마찬가지로 세미콜론이 나올 때까지 여러 줄을 받아 하나의 입력 블록으로 처리하였다. 또한 한 줄에 여러 query가 들어오는 경우를 위해 세미콜론 기준으로 query를 순서대로 분리하였다. 각 query는 개별적으로 파싱 및 실행되며, 파싱 에러나 범위를 벗어난 실행 에러가 발생하면 `Syntax error`를 출력하고 이후 query 처리를 중단하도록 구현하였다.

명세에 정의된 에러 메시지는 별도의 예외 클래스와 메시지 변환 함수를 두어 관리하였다. 이를 통해 명세의 메시지 문자열과 코드 내부의 오류 원인을 분리해서 다룰 수 있게 하였다.

## 3. 테스트 및 검증

회귀 테스트를 위해 `tests/test_run.py`를 작성하였다. 이 테스트는 `run.py`를 실제 subprocess로 실행하여, CLI 출력과 LMDB 기반 영속성까지 함께 검증한다. 현재 다음과 같은 항목을 포함하여 총 14개의 테스트를 작성하였다.

- `CREATE TABLE`, `SHOW TABLES`, `EXPLAIN` 기본 동작
- `INSERT` 및 `SELECT` 동작
- `char` 길이 초과 시 truncation
- `DROP TABLE`, `TRUNCATE TABLE`의 참조 무결성 검사
- rename 이후 foreign key 참조 메타데이터 유지
- 프로그램 재실행 후 스키마 영속성 유지
- duplicate column, duplicate primary key, 잘못된 foreign key/primary key 정의
- 존재하지 않는 테이블에 대한 여러 명령의 오류 메시지
- 대소문자 비구분 처리
- 범위 밖 `SELECT` 구문에 대한 `Syntax error`

테스트는 다음 명령으로 실행할 수 있다.

```bash
./.venv/bin/python -m unittest -v tests.test_run
```

## 4. 구현하지 못한 내용 및 제한 사항

- 프롬프트 문자열은 기존 Project 1-1의 형식을 유지하여 `DB_2018-15042>`로 두었다.
- `grammar.lark`는 Project 1-1의 문법을 유지하고 있으므로, 문법 자체는 과제 범위보다 넓다. 대신 `run.py`에서 실제로 허용하는 구문을 제한하였다.
- `SELECT`는 명세에 맞게 `select * from table_name`만 지원하며, predicate, column selection, join 등은 구현하지 않았다.
- `INSERT` 시 referential integrity까지 완전하게 검사하는 기능은 명세 설명에 따라 다음 프로젝트 범위로 두었다.

## 5. 느낀점 및 기타 사항

이번 과제에서는 단순히 SQL 문장을 파싱하는 단계에서 나아가, 실제로 스키마와 데이터를 저장하고 명령어의 의미를 수행하는 DBMS의 핵심 구조를 직접 설계해볼 수 있었다. 특히 LMDB와 같이 key-value 기반 저장소 위에 관계형 메타데이터를 어떻게 표현할지 고민하는 과정이 인상적이었다.

또한 `RENAME TABLE`처럼 겉보기에 단순해 보이는 기능도, 실제로는 row key 이동과 foreign key 메타데이터 갱신까지 함께 고려해야 한다는 점에서 데이터베이스 내부 구현의 복잡성을 체감할 수 있었다. 마지막으로 자동화된 회귀 테스트를 함께 작성하면서, 구현 이후 수정이 생겨도 기존 기능이 유지되는지 빠르게 확인할 수 있다는 점을 배울 수 있었다.
