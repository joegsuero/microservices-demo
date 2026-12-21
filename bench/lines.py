"""Counts logical lines of code: no comments, no docstrings, no blank lines.

    python bench/lines.py

It normalises with `ast.unparse`, so each file's style doesn't count.
"""

import ast
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def lines(path):
    tree = ast.parse(open(path, encoding='utf-8').read())
    for node in ast.walk(tree):
        body = getattr(node, 'body', None)
        if (isinstance(body, list) and body and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)):
            node.body = body[1:] or [ast.Pass()]
    return sum(1 for line in ast.unparse(tree).splitlines() if line.strip())


def count(*paths):
    total = 0
    for path in paths:
        path = os.path.join(ROOT, path)
        if os.path.isdir(path):
            for base, _, files in os.walk(path):
                total += sum(lines(os.path.join(base, f)) for f in files
                             if f.endswith('.py'))
        else:
            total += lines(path)
    return total


GROUPS = [
    ('Client: the 5 operations by hand (requests)', ['manual/manual_client.py']),
    ('Client: the 5 operations with the framework', ['manual/with_framework.py']),
    ('Contracts (the three services)', ['contracts']),
    ('Catalog service (Django, HTTP+gRPC)', ['services/catalog_django']),
    ('Inventory service (FastAPI+SQLAlchemy, HTTP+gRPC)', ['services/inventory_fastapi']),
    ('Orders service (Flask+SQLAlchemy, HTTP+gRPC)', ['services/orders_flask']),
    ('Shop BFF (async FastAPI)', ['services/shop_bff']),
    ('Test helper: switch transport from the environment (common/connection.py)',
     ['common/connection.py']),
]


def main():
    rows = [(name, count(*paths)) for name, paths in GROUPS]
    width = max(len(n) for n, _ in rows)
    for name, n in rows:
        print(f'{name:<{width}}  {n:>5}')
    return rows


if __name__ == '__main__':
    sys.exit(main() and 0)
