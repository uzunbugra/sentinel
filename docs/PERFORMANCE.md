# Performans ölçümü (SF-603)

`scripts/benchmark.py` çalışan bir yığında iki yolu ölçer ve sonucu `reports/performance/`
altına JSON ve Markdown olarak yazar. Son sonuçlar: [`reports/performance/`](../reports/performance/).

| Yol | Ne ölçülür |
|---|---|
| `POST /transactions` | İstemcinin gördüğü süre ve API'nin kendi ölçtüğü süre (`processing_time_ms`), 1 ve 10 paralel istemciyle |
| Kafka → detector → alarm | İşlemin `transactions` konusuna gönderilmesinden ilk alarmının `alerts` konusundan okunmasına kadar geçen süre; sabit hızda ve toplu gönderimde |

## Çalıştırma

Ölçüm alarm ve graf verisi yazar. Bu yüzden `deploy/bench/compose.bench.yml` aynı servisleri
**ayrı volume'larla** başlatır; geliştirme ve demo verisine dokunmaz. Konteyner adları ve
portlar ortak olduğu için çalışan yığını önce durdurun (`docker compose down`, **`-v` olmadan**).

Gerekenler: `.env` (`SENTINELFLOW_API_KEY` dahil) ve `models/fraud/current/` altında model
([`docs/ml/README.md`](ml/README.md)). Repo kökünde:

```powershell
$env:BENCH_COMMIT = git rev-parse --short HEAD
$bench = @('-f', 'docker-compose.yml', '-f', 'deploy/bench/compose.bench.yml')
docker compose @bench build api detector bench
docker compose @bench run --rm bench python scripts/benchmark.py --label 2027-01-04-ad
```

Linux ve macOS:

```bash
export BENCH_COMMIT=$(git rev-parse --short HEAD)
bench="-f docker-compose.yml -f deploy/bench/compose.bench.yml"
docker compose $bench build api detector bench
docker compose $bench run --rm --user "$(id -u)" bench python scripts/benchmark.py --label 2027-01-04-ad
```

Servisler kendiliğinden başlar, ölçüm bir iki dakika sürer. Bitince kapatın ve **yalnız ölçüm
volume'larını** silin; karşılaştırılacak her ölçüm boş durumdan başlamalıdır:

```powershell
docker compose @bench down
docker volume rm $(docker volume ls -q -f name=sentinelflow-bench-)
```

`--help` bütün ayarları listeler (`--path`, `--runs`, `--rate`, `--burst-count` …).
Önce/sonra karşılaştırmasında aynı bilgisayarı ve aynı ayarları kullanın.

## Sonuçlar nasıl okunur

- **ADR 0003 hedefi** (servis skoru p95 ≤ 30 ms) API'nin kendi ölçtüğü süreyle, tek istemcide
  ve en kötü tekrarla karşılaştırılır. Bu süre skora ek olarak alarmın veritabanına yazılmasını
  da içerir, yani hedefin kapsamından biraz geniştir.
- **Hata** başarısız istek, skorsuz yanıt veya kayıp alarmdır. Kara liste kelimesi taşıyan
  işaretçi işlemler mutlaka alarm üretmelidir; gelmeyen alarm böyle sayılır.
- **Toplu gönderimde gecikme** kuyrukta bekleme süresidir ve gönderilen miktarla büyür. Bu
  satırda anlamlı sayı işlem/sn'dir. Detector tek süreçtir ve sırayla işler.
- **Sabit hız** detector'ın veriminin altında kalmalıdır, yoksa bu satır da kuyruğu ölçer.
- Yük üreticisi servislerle aynı bilgisayarda çalışır ve işlemciyi paylaşır.
- **Alarm sayısı sonucu etkiler:** her alarm veritabanına yazılır, alarmlı işlem daha yavaştır.
  Tekrarları karşılaştırırken bu sütunun da benzer olduğuna bakın.
- Hesaplar 20.000'lik bir havuzdan rastgele seçilir. `--accounts 2000` aynı hesapları dakikalar
  içinde tekrar kullanır; model ve halka sorgusu işlemlerin çoğunu işaretler. Bu, yoğun alarm
  altındaki davranışı gösterir; gerçekçi bir alarm oranı değildir.
- Alarmın WebSocket ile tarayıcıya ulaşması ölçülmez.
