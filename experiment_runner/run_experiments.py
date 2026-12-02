#!/usr/bin/env python3
"""Последовательное измерение существующих алгоритмов ProjectLabyrinth."""
from __future__ import annotations

import argparse
import csv
from datetime import datetime
import hashlib
import json
from pathlib import Path
import platform
import statistics
import sys
import time
import traceback

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from core.maze import generate_maze
from core.algorithms.bfs import bfs
from core.algorithms.bidirectional_bfs import bidirectional_bfs
from core.algorithms.dijkstra import dijkstra
from core.algorithms.a_star import A_star
from core.algorithms.dfs import dfs

SIZES = (11, 51, 101, 251, 499)
PERCENTAGES = (0, 25, 50)
SEEDS = range(1, 6)
ALGORITHMS = (("BFS", bfs), ("Bi-BFS", bidirectional_bfs), ("Дейкстра", dijkstra), ("A*", A_star), ("DFS", dfs))
COLUMNS = ("№ поля", "Размер", "Seed", "Удаление стен, %", "Алгоритм", "t1, мс", "t2, мс", "t3, мс", "t4, мс", "t5, мс", "Медиана, мс", "Обработано клеток", "Длина пути, переходов")


def fingerprint(maze):
    data = (maze.grid, maze.start, maze.end)
    return hashlib.sha256(json.dumps(data, separators=(',', ':')).encode()).digest()


def check_result(maze, result):
    path, distance = result['path'], result['distance']
    if result['visited_count'] != len(result['visited_order']):
        raise ValueError('Некорректный счётчик обработанных клеток')
    if distance is None:
        if path:
            raise ValueError('Путь присутствует при отсутствии расстояния')
        return
    if not path or path[0] != maze.start or path[-1] != maze.end or distance != len(path) - 1:
        raise ValueError('Некорректные концы или длина пути')
    if any(not maze.is_free(*p) for p in path) or any(abs(a[0]-b[0]) + abs(a[1]-b[1]) != 1 for a, b in zip(path, path[1:])):
        raise ValueError('Путь проходит через стену или несоседние клетки')


def run(sizes, percentages, seeds, output):
    output.mkdir(parents=True, exist_ok=False)
    csv_path = output / 'results.csv'
    log_path = output / 'experiment_log.txt'
    total = len(sizes) * len(percentages) * len(seeds)
    failures = 0
    rows = 0
    with log_path.open('w', encoding='utf-8', buffering=1) as log, csv_path.open('w', encoding='utf-8-sig', newline='', buffering=1) as file:
        def report(message):
            print(message, flush=True)
            print(message, file=log, flush=True)
        report(f'Python: {sys.version}\nПлатформа: {platform.platform()}\nПроцессор: {platform.processor() or platform.machine()}')
        try:
            report('Процессор (модель): ' + next(line.split(':', 1)[1].strip() for line in Path('/proc/cpuinfo').read_text().splitlines() if line.startswith('model name')))
            report('Память: ' + next(line for line in Path('/proc/meminfo').read_text().splitlines() if line.startswith('MemTotal:')))
        except (OSError, StopIteration):
            report('Сведения о процессоре или памяти через /proc недоступны')
        writer = csv.writer(file, delimiter=';')
        writer.writerow(COLUMNS)
        field = 0
        for size in sizes:
            for percentage in percentages:
                for seed in seeds:
                    field += 1
                    report(f'Поле {field}/{total}: {size}×{size}, удаление {percentage}%, seed {seed}')
                    try:
                        maze = generate_maze(size, size, seed=seed, wall_removal_chance=percentage / 100)
                        original = fingerprint(maze)
                        # Проверка воспроизводимости проходит вне измерений.
                        duplicate = generate_maze(size, size, seed=seed, wall_removal_chance=percentage / 100)
                        if fingerprint(duplicate) != original:
                            raise ValueError('Генерация не воспроизводится')
                        del duplicate
                    except Exception:
                        failures += len(ALGORITHMS)
                        report('Ошибка генерации:\n' + traceback.format_exc())
                        continue
                    bfs_distance = None
                    bfs_ok = False
                    for name, algorithm in ALGORITHMS:
                        try:
                            times = []
                            first = None
                            for _ in range(5):
                                started = time.perf_counter_ns()
                                result = algorithm(maze)
                                elapsed = time.perf_counter_ns() - started
                                times.append(elapsed)
                                check_result(maze, result)
                                signature = (result['distance'], result['visited_count'], result['path'])
                                if first is None:
                                    first = signature
                                elif signature != first:
                                    raise ValueError('Результаты повторов различаются')
                                if fingerprint(maze) != original:
                                    raise ValueError('Алгоритм изменил лабиринт')
                                del result
                            distance, visited, _ = first
                            if name == 'BFS':
                                bfs_distance, bfs_ok = distance, True
                            elif name in ('Bi-BFS', 'Дейкстра', 'A*'):
                                if not bfs_ok:
                                    raise ValueError('Нет результата BFS для проверки кратчайшего пути')
                                if distance != bfs_distance:
                                    raise ValueError(f'Длина пути {distance} не совпадает с BFS: {bfs_distance}')
                            writer.writerow([field, size, seed, percentage, name, *(n / 1_000_000 for n in times), statistics.median(times) / 1_000_000, visited, distance if distance is not None else 'Нет пути'])
                            file.flush()
                            rows += 1
                        except Exception:
                            failures += 1
                            report(f'Ошибка {name}:\n' + traceback.format_exc())
                            if fingerprint(maze) != original:
                                report('Поле изменено; оставшиеся алгоритмы пропущены')
                                failures += len(ALGORITHMS) - [n for n, _ in ALGORITHMS].index(name) - 1
                                break
        report(f'Завершено: полей {field}/{total}, строк {rows}/{total * len(ALGORITHMS)}, ошибок {failures}')
    return failures == 0 and rows == total * len(ALGORITHMS)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--smoke', action='store_true', help='проверка на одном поле 11×11')
    parser.add_argument('--output', type=Path, help='новый каталог результатов; не должен существовать')
    args = parser.parse_args()
    output = args.output or Path(__file__).resolve().parent / 'runs' / datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    ok = run((11,) if args.smoke else SIZES, (0,) if args.smoke else PERCENTAGES, (1,) if args.smoke else SEEDS, output)
    print(f'Результаты: {output.resolve()}')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
