"""Точка входа фонового прогона сверки в отдельном процессе.

Запуск: python -m app.api.reconciliation_worker <run_id> <batch_ids,через,запятую> <source_ids,через,запятую>
Процесс изолирован от сервера: статус сверки читается и пишется через БД.
"""
import asyncio
import sys


def main() -> None:
    run_id = int(sys.argv[1])
    batch_ids = [int(value) for value in sys.argv[2].split(",") if value]
    source_ids = {int(value) for value in sys.argv[3].split(",") if value}

    from app.api.endpoints.reconciliations import _execute_run
    asyncio.run(_execute_run(run_id, batch_ids, source_ids))


if __name__ == "__main__":
    main()
