# Performans ölçümü: 2026-12-30-thread-sonra-1

- Tarih: 2026-12-30T22:32:13+00:00 · commit: `4fbaef1`
- Donanım: Intel(R) Xeon(R) Processor @ 2.30GHz, 4 çekirdek, 15.7 GiB · Linux-6.18.44-fc-v5796-x86_64-with-glibc2.41
- Yük: 20000 hesap, her 10 işlemde bir kesin alarm (sabit hızda her işlem), tohum 7
- API 2.4.1 · model: fraud-lgbm-20261030-0e0c647

**Servis skoru p95 (tek istemci, API içinde, en kötü tekrar): 4.13 ms; hedef ≤ 30 ms (ADR 0003 §8): geçti.**

| Ölçüm | Tekrar | örnek | alarm | p50 (ms) | p95 (ms) | p99 (ms) | işlem/sn | hata |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| `POST /transactions`, 1 istemci, istemciden | 1 | 1000 | 3 | 4.6 | 7.1 | 9.4 | 193.0 | 0 |
| `POST /transactions`, 1 istemci, istemciden | 2 | 1000 | 20 | 4.4 | 5.2 | 7.3 | 222.0 | 0 |
| `POST /transactions`, 1 istemci, istemciden | 3 | 1000 | 39 | 4.0 | 4.9 | 6.9 | 238.1 | 0 |
| `POST /transactions`, 1 istemci, istemciden | **medyan** | 3000 | 62 | 4.4 | 5.2 | 7.3 | 222.0 | 0 |
| `POST /transactions`, 1 istemci, API içinde | 1 | 1000 | 3 | 2.7 | 4.1 | 6.2 | 193.0 | 0 |
| `POST /transactions`, 1 istemci, API içinde | 2 | 1000 | 20 | 2.6 | 3.2 | 5.3 | 222.0 | 0 |
| `POST /transactions`, 1 istemci, API içinde | 3 | 1000 | 39 | 2.4 | 3.0 | 5.2 | 238.1 | 0 |
| `POST /transactions`, 1 istemci, API içinde | **medyan** | 3000 | 62 | 2.6 | 3.2 | 5.3 | 222.0 | 0 |
| `POST /transactions`, 10 istemci, istemciden | 1 | 1000 | 2 | 29.1 | 35.8 | 45.0 | 333.9 | 0 |
| `POST /transactions`, 10 istemci, istemciden | 2 | 1000 | 22 | 27.9 | 31.7 | 34.5 | 354.4 | 0 |
| `POST /transactions`, 10 istemci, istemciden | 3 | 1000 | 46 | 28.0 | 32.5 | 41.4 | 338.1 | 0 |
| `POST /transactions`, 10 istemci, istemciden | **medyan** | 3000 | 70 | 28.0 | 32.5 | 41.4 | 338.1 | 0 |
| `POST /transactions`, 10 istemci, API içinde | 1 | 1000 | 2 | 26.5 | 32.2 | 39.3 | 333.9 | 0 |
| `POST /transactions`, 10 istemci, API içinde | 2 | 1000 | 22 | 25.4 | 29.1 | 31.5 | 354.4 | 0 |
| `POST /transactions`, 10 istemci, API içinde | 3 | 1000 | 46 | 25.7 | 30.1 | 35.4 | 338.1 | 0 |
| `POST /transactions`, 10 istemci, API içinde | **medyan** | 3000 | 70 | 25.7 | 30.1 | 35.4 | 338.1 | 0 |
| Kafka → detector → alarm, sabit 20 işlem/sn | 1 | 200 | 200 | 33.0 | 253.4 | 377.4 | 20.0 | 0 |
| Kafka → detector → alarm, sabit 20 işlem/sn | 2 | 200 | 200 | 24.7 | 39.9 | 95.3 | 20.0 | 0 |
| Kafka → detector → alarm, sabit 20 işlem/sn | 3 | 200 | 200 | 20.4 | 23.6 | 27.0 | 20.1 | 0 |
| Kafka → detector → alarm, sabit 20 işlem/sn | **medyan** | 600 | 600 | 24.7 | 39.9 | 95.3 | 20.0 | 0 |
| Kafka → detector → alarm, 500 işlem birden | 1 | 50 | 50 | 4148.4 | 6994.4 | 7232.0 | 68.5 | 0 |
| Kafka → detector → alarm, 500 işlem birden | 2 | 50 | 50 | 2360.7 | 4333.8 | 4570.1 | 108.0 | 0 |
| Kafka → detector → alarm, 500 işlem birden | 3 | 53 | 53 | 2277.2 | 4622.5 | 4720.8 | 105.0 | 0 |
| Kafka → detector → alarm, 500 işlem birden | **medyan** | 153 | 153 | 2360.7 | 4622.5 | 4720.8 | 105.0 | 0 |

Medyan satırında örnek, alarm ve hata toplamdır. Alarm: alarm üreten işlem. Hata: başarısız istek veya kayıp alarm.
