# Performans ölçümü: 2027-01-02-surum-adayi

- Tarih: 2027-01-02T01:45:14+00:00 · commit: `d520adf` + açık PR'lar
- Donanım: Intel(R) Xeon(R) Processor @ 2.10GHz, 4 çekirdek, 15.7 GiB · Linux-6.18.44-fc-v5796-x86_64-with-glibc2.41
- Yük: 20000 hesap, her 10 işlemde bir kesin alarm (sabit hızda her işlem), tohum 7
- API 2.5.0 · model: fraud-lgbm-20261030-0e0c647

**Servis skoru p95 (tek istemci, API içinde, en kötü tekrar): 11.62 ms; hedef ≤ 30 ms (ADR 0003 §8): geçti.**

| Ölçüm | Tekrar | örnek | alarm | p50 (ms) | p95 (ms) | p99 (ms) | işlem/sn | hata |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| `POST /transactions`, 1 istemci, istemciden | 1 | 1000 | 3 | 7.6 | 9.1 | 10.9 | 128.9 | 0 |
| `POST /transactions`, 1 istemci, istemciden | 2 | 1000 | 27 | 8.2 | 10.5 | 15.3 | 117.5 | 0 |
| `POST /transactions`, 1 istemci, istemciden | 3 | 1000 | 65 | 9.1 | 14.3 | 18.5 | 104.9 | 0 |
| `POST /transactions`, 1 istemci, istemciden | **medyan** | 3000 | 95 | 8.2 | 10.5 | 15.3 | 117.5 | 0 |
| `POST /transactions`, 1 istemci, API içinde | 1 | 1000 | 3 | 5.2 | 6.3 | 7.1 | 128.9 | 0 |
| `POST /transactions`, 1 istemci, API içinde | 2 | 1000 | 27 | 5.5 | 7.3 | 12.5 | 117.5 | 0 |
| `POST /transactions`, 1 istemci, API içinde | 3 | 1000 | 65 | 6.1 | 11.6 | 15.2 | 104.9 | 0 |
| `POST /transactions`, 1 istemci, API içinde | **medyan** | 3000 | 95 | 5.5 | 7.3 | 12.5 | 117.5 | 0 |
| `POST /transactions`, 10 istemci, istemciden | 1 | 1000 | 2 | 58.6 | 65.9 | 68.9 | 169.4 | 0 |
| `POST /transactions`, 10 istemci, istemciden | 2 | 1000 | 28 | 71.5 | 82.9 | 88.8 | 139.0 | 0 |
| `POST /transactions`, 10 istemci, istemciden | 3 | 1000 | 74 | 77.5 | 92.6 | 101.0 | 126.7 | 0 |
| `POST /transactions`, 10 istemci, istemciden | **medyan** | 3000 | 104 | 71.5 | 82.9 | 88.8 | 139.0 | 0 |
| `POST /transactions`, 10 istemci, API içinde | 1 | 1000 | 2 | 55.6 | 62.7 | 65.4 | 169.4 | 0 |
| `POST /transactions`, 10 istemci, API içinde | 2 | 1000 | 28 | 68.1 | 79.3 | 85.0 | 139.0 | 0 |
| `POST /transactions`, 10 istemci, API içinde | 3 | 1000 | 74 | 73.9 | 88.4 | 96.2 | 126.7 | 0 |
| `POST /transactions`, 10 istemci, API içinde | **medyan** | 3000 | 104 | 68.1 | 79.3 | 85.0 | 139.0 | 0 |
| Kafka → detector → alarm, sabit 20 işlem/sn | 1 | 200 | 200 | 32.8 | 177.4 | 304.2 | 20.0 | 0 |
| Kafka → detector → alarm, sabit 20 işlem/sn | 2 | 200 | 200 | 28.4 | 123.6 | 289.6 | 20.0 | 0 |
| Kafka → detector → alarm, sabit 20 işlem/sn | 3 | 200 | 200 | 26.7 | 39.6 | 55.7 | 20.1 | 0 |
| Kafka → detector → alarm, sabit 20 işlem/sn | **medyan** | 600 | 600 | 28.4 | 123.6 | 289.6 | 20.0 | 0 |
| Kafka → detector → alarm, 500 işlem birden | 1 | 50 | 50 | 4859.6 | 8323.5 | 8612.9 | 57.6 | 0 |
| Kafka → detector → alarm, 500 işlem birden | 2 | 50 | 50 | 3833.6 | 6689.6 | 6984.9 | 70.8 | 0 |
| Kafka → detector → alarm, 500 işlem birden | 3 | 53 | 53 | 3704.9 | 6285.4 | 6440.3 | 76.6 | 0 |
| Kafka → detector → alarm, 500 işlem birden | **medyan** | 153 | 153 | 3833.6 | 6689.6 | 6984.9 | 70.8 | 0 |

Medyan satırında örnek, alarm ve hata toplamdır. Alarm: alarm üreten işlem. Hata: başarısız istek veya kayıp alarm.
