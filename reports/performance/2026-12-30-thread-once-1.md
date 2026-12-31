# Performans ölçümü: 2026-12-30-thread-once-1

- Tarih: 2026-12-30T22:29:51+00:00 · commit: `2273f9e`
- Donanım: Intel(R) Xeon(R) Processor @ 2.30GHz, 4 çekirdek, 15.7 GiB · Linux-6.18.44-fc-v5796-x86_64-with-glibc2.41
- Yük: 20000 hesap, her 10 işlemde bir kesin alarm (sabit hızda her işlem), tohum 7
- API 2.4.1 · model: fraud-lgbm-20261030-0e0c647

**Servis skoru p95 (tek istemci, API içinde, en kötü tekrar): 9.26 ms; hedef ≤ 30 ms (ADR 0003 §8): geçti.**

| Ölçüm | Tekrar | örnek | alarm | p50 (ms) | p95 (ms) | p99 (ms) | işlem/sn | hata |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| `POST /transactions`, 1 istemci, istemciden | 1 | 1000 | 3 | 4.2 | 12.2 | 15.7 | 168.2 | 0 |
| `POST /transactions`, 1 istemci, istemciden | 2 | 1000 | 20 | 4.0 | 7.2 | 10.9 | 224.6 | 0 |
| `POST /transactions`, 1 istemci, istemciden | 3 | 1000 | 39 | 4.6 | 9.6 | 14.3 | 188.9 | 0 |
| `POST /transactions`, 1 istemci, istemciden | **medyan** | 3000 | 62 | 4.2 | 9.6 | 14.3 | 188.9 | 0 |
| `POST /transactions`, 1 istemci, API içinde | 1 | 1000 | 3 | 2.2 | 9.3 | 12.3 | 168.2 | 0 |
| `POST /transactions`, 1 istemci, API içinde | 2 | 1000 | 20 | 2.1 | 4.9 | 8.5 | 224.6 | 0 |
| `POST /transactions`, 1 istemci, API içinde | 3 | 1000 | 39 | 2.5 | 6.6 | 10.8 | 188.9 | 0 |
| `POST /transactions`, 1 istemci, API içinde | **medyan** | 3000 | 62 | 2.2 | 6.6 | 10.8 | 188.9 | 0 |
| `POST /transactions`, 10 istemci, istemciden | 1 | 1000 | 2 | 35.0 | 94.0 | 120.6 | 230.9 | 0 |
| `POST /transactions`, 10 istemci, istemciden | 2 | 1000 | 22 | 32.1 | 52.0 | 80.2 | 279.3 | 0 |
| `POST /transactions`, 10 istemci, istemciden | 3 | 1000 | 46 | 37.0 | 59.6 | 75.1 | 252.7 | 0 |
| `POST /transactions`, 10 istemci, istemciden | **medyan** | 3000 | 70 | 35.0 | 59.6 | 80.2 | 252.7 | 0 |
| `POST /transactions`, 10 istemci, API içinde | 1 | 1000 | 2 | 2.3 | 8.6 | 11.7 | 230.9 | 0 |
| `POST /transactions`, 10 istemci, API içinde | 2 | 1000 | 22 | 2.2 | 4.7 | 7.8 | 279.3 | 0 |
| `POST /transactions`, 10 istemci, API içinde | 3 | 1000 | 46 | 2.5 | 5.7 | 8.2 | 252.7 | 0 |
| `POST /transactions`, 10 istemci, API içinde | **medyan** | 3000 | 70 | 2.3 | 5.7 | 8.2 | 252.7 | 0 |
| Kafka → detector → alarm, sabit 20 işlem/sn | 1 | 200 | 200 | 33.4 | 120.8 | 212.9 | 20.0 | 0 |
| Kafka → detector → alarm, sabit 20 işlem/sn | 2 | 200 | 200 | 28.0 | 39.7 | 56.8 | 20.1 | 0 |
| Kafka → detector → alarm, sabit 20 işlem/sn | 3 | 200 | 200 | 25.0 | 34.1 | 38.1 | 20.0 | 0 |
| Kafka → detector → alarm, sabit 20 işlem/sn | **medyan** | 600 | 600 | 28.0 | 39.7 | 56.8 | 20.0 | 0 |
| Kafka → detector → alarm, 500 işlem birden | 1 | 50 | 50 | 3845.7 | 6727.2 | 6998.2 | 70.7 | 0 |
| Kafka → detector → alarm, 500 işlem birden | 2 | 50 | 50 | 3303.5 | 5885.4 | 6186.0 | 79.8 | 0 |
| Kafka → detector → alarm, 500 işlem birden | 3 | 53 | 53 | 3452.6 | 5516.2 | 5602.3 | 88.7 | 0 |
| Kafka → detector → alarm, 500 işlem birden | **medyan** | 153 | 153 | 3452.6 | 5885.4 | 6186.0 | 79.8 | 0 |

Medyan satırında örnek, alarm ve hata toplamdır. Alarm: alarm üreten işlem. Hata: başarısız istek veya kayıp alarm.
