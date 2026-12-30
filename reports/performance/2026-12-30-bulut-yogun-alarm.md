# Performans ölçümü: 2026-12-30-bulut-yogun-alarm

- Tarih: 2026-12-30T18:50:37+00:00 · commit: `58566ad`
- Donanım: Intel(R) Xeon(R) Processor @ 2.30GHz, 4 çekirdek, 15.7 GiB · Linux-6.18.44-fc-v5796-x86_64-with-glibc2.41
- Yük: 2000 hesap, her 10 işlemde bir kesin alarm (sabit hızda her işlem), tohum 7
- API 2.4.1 · model: fraud-lgbm-20261030-0e0c647

**Servis skoru p95 (tek istemci, API içinde, en kötü tekrar): 11.48 ms; hedef ≤ 30 ms (ADR 0003 §8): geçti.**

| Ölçüm | Tekrar | örnek | alarm | p50 (ms) | p95 (ms) | p99 (ms) | işlem/sn | hata |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| `POST /transactions`, 1 istemci, istemciden | 1 | 1000 | 74 | 3.1 | 9.3 | 12.9 | 229.2 | 0 |
| `POST /transactions`, 1 istemci, istemciden | 2 | 1000 | 524 | 6.3 | 11.4 | 15.0 | 158.2 | 0 |
| `POST /transactions`, 1 istemci, istemciden | 3 | 1000 | 797 | 7.0 | 15.2 | 19.2 | 125.5 | 0 |
| `POST /transactions`, 1 istemci, istemciden | **medyan** | 3000 | 1395 | 6.3 | 11.4 | 15.0 | 158.2 | 0 |
| `POST /transactions`, 1 istemci, API içinde | 1 | 1000 | 74 | 1.0 | 6.4 | 9.0 | 229.2 | 0 |
| `POST /transactions`, 1 istemci, API içinde | 2 | 1000 | 524 | 4.0 | 8.6 | 11.5 | 158.2 | 0 |
| `POST /transactions`, 1 istemci, API içinde | 3 | 1000 | 797 | 4.4 | 11.5 | 14.8 | 125.5 | 0 |
| `POST /transactions`, 1 istemci, API içinde | **medyan** | 3000 | 1395 | 4.0 | 8.6 | 11.5 | 158.2 | 0 |
| `POST /transactions`, 10 istemci, istemciden | 1 | 1000 | 298 | 34.9 | 57.0 | 67.0 | 268.8 | 0 |
| `POST /transactions`, 10 istemci, istemciden | 2 | 1000 | 672 | 46.7 | 74.1 | 101.7 | 204.1 | 0 |
| `POST /transactions`, 10 istemci, istemciden | 3 | 1000 | 895 | 42.0 | 69.2 | 111.7 | 219.2 | 0 |
| `POST /transactions`, 10 istemci, istemciden | **medyan** | 3000 | 1865 | 42.0 | 69.2 | 101.7 | 219.2 | 0 |
| `POST /transactions`, 10 istemci, API içinde | 1 | 1000 | 298 | 1.2 | 6.5 | 9.5 | 268.8 | 0 |
| `POST /transactions`, 10 istemci, API içinde | 2 | 1000 | 672 | 3.8 | 7.5 | 11.5 | 204.1 | 0 |
| `POST /transactions`, 10 istemci, API içinde | 3 | 1000 | 895 | 3.4 | 6.0 | 8.8 | 219.2 | 0 |
| `POST /transactions`, 10 istemci, API içinde | **medyan** | 3000 | 1865 | 3.4 | 6.5 | 9.5 | 219.2 | 0 |
| Kafka → detector → alarm, sabit 20 işlem/sn | 1 | 200 | 200 | 33.3 | 96.8 | 160.6 | 20.0 | 0 |
| Kafka → detector → alarm, sabit 20 işlem/sn | 2 | 200 | 200 | 25.6 | 31.9 | 34.6 | 20.0 | 0 |
| Kafka → detector → alarm, sabit 20 işlem/sn | 3 | 200 | 200 | 21.6 | 26.3 | 120.2 | 20.1 | 0 |
| Kafka → detector → alarm, sabit 20 işlem/sn | **medyan** | 600 | 600 | 25.6 | 31.9 | 120.2 | 20.0 | 0 |
| Kafka → detector → alarm, 500 işlem birden | 1 | 66 | 66 | 5548.0 | 8040.1 | 8224.8 | 60.7 | 0 |
| Kafka → detector → alarm, 500 işlem birden | 2 | 145 | 145 | 3660.5 | 6502.9 | 6678.6 | 73.6 | 0 |
| Kafka → detector → alarm, 500 işlem birden | 3 | 214 | 214 | 2877.9 | 5021.9 | 5181.3 | 95.0 | 0 |
| Kafka → detector → alarm, 500 işlem birden | **medyan** | 425 | 425 | 3660.5 | 6502.9 | 6678.6 | 73.6 | 0 |

Medyan satırında örnek, alarm ve hata toplamdır. Alarm: alarm üreten işlem. Hata: başarısız istek veya kayıp alarm.
