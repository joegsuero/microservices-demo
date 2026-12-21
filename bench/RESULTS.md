# Results of `bench/measure.py`

One run, n = 300 per row (the full purchase, 60), all on loopback on the same machine. Python 3.13.18.

| Operation | Client | p50 (ms) | p95 (ms) |
|:--|:--|--:|--:|
| get Product (Django) | by hand (requests) | 2.96 | 4.07 |
| list 50 Stock (FastAPI) | by hand (requests) | 3.33 | 4.54 |
| action reserve+release (FastAPI) | by hand (requests) | 9.91 | 16.78 |
| get Product (Django) | framework, http | 3.31 | 5.67 |
| list 50 Stock (FastAPI) | framework, http | 3.96 | 7.30 |
| action reserve+release (FastAPI) | framework, http | 12.33 | 18.53 |
| get Product (Django) | framework, grpc | 2.14 | 4.65 |
| list 50 Stock (FastAPI) | framework, grpc | 3.42 | 4.55 |
| action reserve+release (FastAPI) | framework, grpc | 8.02 | 12.51 |
| full purchase (4 services) | mesh http | 23.65 | 28.73 |
| full purchase (4 services) | mesh grpc | 18.38 | 25.59 |

The full purchase is now a one-line order taken down the multi-line path
(an `id__in` query to the catalog, charged items in JSON). Compared on the
same day with the previous demo and framework, see docs/findings/FINDINGS.md §0: the
machine was slower than when 16.7 and 12.6 ms were recorded.
