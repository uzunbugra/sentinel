# Performans ölçümü: 2026-12-30-thread-once-2

- Tarih: 2026-12-30T22:36:39+00:00 · commit: `2273f9e`
- Donanım: Intel(R) Xeon(R) Processor @ 2.30GHz, 4 çekirdek, 15.7 GiB · Linux-6.18.44-fc-v5796-x86_64-with-glibc2.41
- Yük: 20000 hesap, her 10 işlemde bir kesin alarm (sabit hızda her işlem), tohum 7
- API 2.4.1 · model: fraud-lgbm-20261030-0e0c647

**Servis skoru p95 (tek istemci, API içinde, en kötü tekrar): 9.44 ms; hedef ≤ 30 ms (ADR 0003 §8): geçti.**

| Ölçüm | Tekrar | örnek | alarm | p50 (ms) | p95 (ms) | p99 (ms) | işlem/sn | hata |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| `POST /transactions`, 1 istemci, istemciden | 1 | 1000 | 3 | 4.2 | 11.8 | 16.2 | 172.5 | 0 |
| `POST /transactions`, 1 istemci, istemciden | 2 | 1000 | 20 | 3.8 | 6.2 | 10.2 | 246.1 | 0 |
| `POST /transactions`, 1 istemci, istemciden | 3 | 1000 | 39 | 3.8 | 7.9 | 11.1 | 233.0 | 0 |
| `POST /transactions`, 1 istemci, istemciden | **medyan** | 3000 | 62 | 3.8 | 7.9 | 11.1 | 233.0 | 0 |
| `POST /transactions`, 1 istemci, API içinde | 1 | 1000 | 3 | 2.2 | 9.4 | 12.3 | 172.5 | 0 |
| `POST /transactions`, 1 istemci, API içinde | 2 | 1000 | 20 | 2.0 | 3.8 | 7.9 | 246.1 | 0 |
| `POST /transactions`, 1 istemci, API içinde | 3 | 1000 | 39 | 2.0 | 5.5 | 8.8 | 233.0 | 0 |
| `POST /transactions`, 1 istemci, API içinde | **medyan** | 3000 | 62 | 2.0 | 5.5 | 8.8 | 233.0 | 0 |
| `POST /transactions`, 10 istemci, istemciden | 1 | 1000 | 2 | 33.3 | 88.1 | 115.0 | 238.7 | 0 |
| `POST /transactions`, 10 istemci, istemciden | 2 | 1000 | 22 | 29.0 | 49.0 | 74.6 | 309.9 | 0 |
| `POST /transactions`, 10 istemci, istemciden | 3 | 1000 | 46 | 29.8 | 45.5 | 57.1 | 312.5 | 0 |
| `POST /transactions`, 10 istemci, istemciden | **medyan** | 3000 | 70 | 29.8 | 49.0 | 74.6 | 309.9 | 0 |
| `POST /transactions`, 10 istemci, API içinde | 1 | 1000 | 2 | 2.1 | 8.2 | 10.7 | 238.7 | 0 |
| `POST /transactions`, 10 istemci, API içinde | 2 | 1000 | 22 | 2.0 | 4.5 | 7.2 | 309.9 | 0 |
| `POST /transactions`, 10 istemci, API içinde | 3 | 1000 | 46 | 2.0 | 4.5 | 7.6 | 312.5 | 0 |
| `POST /transactions`, 10 istemci, API içinde | **medyan** | 3000 | 70 | 2.0 | 4.5 | 7.6 | 309.9 | 0 |
| Kafka → detector → alarm, sabit 20 işlem/sn | 1 | 200 | 200 | 30.6 | 59.3 | 187.2 | 20.0 | 0 |
| Kafka → detector → alarm, sabit 20 işlem/sn | 2 | 200 | 200 | 22.1 | 33.9 | 39.5 | 20.1 | 0 |
| Kafka → detector → alarm, sabit 20 işlem/sn | 3 | 200 | 200 | 20.1 | 24.8 | 27.1 | 20.1 | 0 |
| Kafka → detector → alarm, sabit 20 işlem/sn | **medyan** | 600 | 600 | 22.1 | 33.9 | 39.5 | 20.1 | 0 |
| Kafka → detector → alarm, 500 işlem birden | 1 | 50 | 50 | 3639.9 | 6039.6 | 6243.7 | 79.3 | 0 |
| Kafka → detector → alarm, 500 işlem birden | 2 | 50 | 50 | 2277.7 | 4188.6 | 4366.4 | 113.2 | 0 |
| Kafka → detector → alarm, 500 işlem birden | 3 | 53 | 53 | 3615.8 | 5482.7 | 5697.0 | 86.6 | 0 |
| Kafka → detector → alarm, 500 işlem birden | **medyan** | 153 | 153 | 3615.8 | 5482.7 | 5697.0 | 86.6 | 0 |

Medyan satırında örnek, alarm ve hata toplamdır. Alarm: alarm üreten işlem. Hata: başarısız istek veya kayıp alarm.
