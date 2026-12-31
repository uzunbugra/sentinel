# Performans ölçümü: 2026-12-30-thread-sonra-2

- Tarih: 2026-12-30T22:34:28+00:00 · commit: `4fbaef1`
- Donanım: Intel(R) Xeon(R) Processor @ 2.30GHz, 4 çekirdek, 15.7 GiB · Linux-6.18.44-fc-v5796-x86_64-with-glibc2.41
- Yük: 20000 hesap, her 10 işlemde bir kesin alarm (sabit hızda her işlem), tohum 7
- API 2.4.1 · model: fraud-lgbm-20261030-0e0c647

**Servis skoru p95 (tek istemci, API içinde, en kötü tekrar): 2.97 ms; hedef ≤ 30 ms (ADR 0003 §8): geçti.**

| Ölçüm | Tekrar | örnek | alarm | p50 (ms) | p95 (ms) | p99 (ms) | işlem/sn | hata |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| `POST /transactions`, 1 istemci, istemciden | 1 | 1000 | 3 | 4.0 | 4.5 | 5.4 | 235.4 | 0 |
| `POST /transactions`, 1 istemci, istemciden | 2 | 1000 | 20 | 4.0 | 4.8 | 6.7 | 240.3 | 0 |
| `POST /transactions`, 1 istemci, istemciden | 3 | 1000 | 39 | 4.0 | 4.9 | 6.8 | 243.7 | 0 |
| `POST /transactions`, 1 istemci, istemciden | **medyan** | 3000 | 62 | 4.0 | 4.8 | 6.7 | 240.3 | 0 |
| `POST /transactions`, 1 istemci, API içinde | 1 | 1000 | 3 | 2.3 | 2.6 | 3.3 | 235.4 | 0 |
| `POST /transactions`, 1 istemci, API içinde | 2 | 1000 | 20 | 2.4 | 2.9 | 5.0 | 240.3 | 0 |
| `POST /transactions`, 1 istemci, API içinde | 3 | 1000 | 39 | 2.3 | 3.0 | 5.0 | 243.7 | 0 |
| `POST /transactions`, 1 istemci, API içinde | **medyan** | 3000 | 62 | 2.3 | 2.9 | 5.0 | 240.3 | 0 |
| `POST /transactions`, 10 istemci, istemciden | 1 | 1000 | 2 | 26.3 | 41.6 | 44.8 | 339.8 | 0 |
| `POST /transactions`, 10 istemci, istemciden | 2 | 1000 | 22 | 25.2 | 28.2 | 30.3 | 391.5 | 0 |
| `POST /transactions`, 10 istemci, istemciden | 3 | 1000 | 46 | 25.5 | 29.6 | 39.0 | 370.3 | 0 |
| `POST /transactions`, 10 istemci, istemciden | **medyan** | 3000 | 70 | 25.5 | 29.6 | 39.0 | 370.3 | 0 |
| `POST /transactions`, 10 istemci, API içinde | 1 | 1000 | 2 | 23.9 | 38.3 | 41.9 | 339.8 | 0 |
| `POST /transactions`, 10 istemci, API içinde | 2 | 1000 | 22 | 23.1 | 26.1 | 27.6 | 391.5 | 0 |
| `POST /transactions`, 10 istemci, API içinde | 3 | 1000 | 46 | 23.3 | 27.5 | 30.8 | 370.3 | 0 |
| `POST /transactions`, 10 istemci, API içinde | **medyan** | 3000 | 70 | 23.3 | 27.5 | 30.8 | 370.3 | 0 |
| Kafka → detector → alarm, sabit 20 işlem/sn | 1 | 200 | 200 | 28.2 | 85.7 | 148.7 | 20.1 | 0 |
| Kafka → detector → alarm, sabit 20 işlem/sn | 2 | 200 | 200 | 21.3 | 30.8 | 76.7 | 20.1 | 0 |
| Kafka → detector → alarm, sabit 20 işlem/sn | 3 | 200 | 200 | 19.3 | 24.0 | 25.8 | 20.1 | 0 |
| Kafka → detector → alarm, sabit 20 işlem/sn | **medyan** | 600 | 600 | 21.3 | 30.8 | 76.7 | 20.1 | 0 |
| Kafka → detector → alarm, 500 işlem birden | 1 | 50 | 50 | 3297.8 | 5808.0 | 5990.5 | 82.8 | 0 |
| Kafka → detector → alarm, 500 işlem birden | 2 | 50 | 50 | 2857.7 | 4764.3 | 4936.2 | 100.4 | 0 |
| Kafka → detector → alarm, 500 işlem birden | 3 | 53 | 53 | 2229.9 | 3886.3 | 3981.5 | 124.5 | 0 |
| Kafka → detector → alarm, 500 işlem birden | **medyan** | 153 | 153 | 2857.7 | 4764.3 | 4936.2 | 100.4 | 0 |

Medyan satırında örnek, alarm ve hata toplamdır. Alarm: alarm üreten işlem. Hata: başarısız istek veya kayıp alarm.
