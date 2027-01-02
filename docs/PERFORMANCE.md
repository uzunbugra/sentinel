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

## İlk sonuçlar (30 Aralık 2026)

Bulutta 4 çekirdekli bir sanal makinede, commit `58566ad`; üç tekrarın medyanı, hata 0:

| Ölçüm | [Normal yük](../reports/performance/2026-12-30-bulut.md) | [Yoğun alarm](../reports/performance/2026-12-30-bulut-yogun-alarm.md) |
|---|---:|---:|
| Servis skoru p95, tek istemci (en kötü tekrar; hedef ≤ 30 ms) | 6,0 ms | 11,5 ms |
| `POST /transactions` p95, tek istemci | 7,9 ms | 11,4 ms |
| `POST /transactions` verimi, 10 istemci | 319 işlem/sn | 219 işlem/sn |
| Kafka → alarm p50 / p95, 20 işlem/sn | 25,5 / 33,5 ms | 25,6 / 31,9 ms |
| Detector verimi, 500 işlem birden | 104 işlem/sn | 74 işlem/sn |

Bu sayılar demo bilgisayarını temsil etmez; final raporu için orada da ölçülmelidir. Burada
Debian paket sunucusuna erişim olmadığından `Dockerfile` yerine aynı kodu ve Python 3.11'i
taşıyan geçici bir imaj, Neo4j'de de yalnız APOC eklentisi (GDS olmadan) kullanıldı.

## Kalıcı hesap geçmişinin etkisi (SF-605)

Aynı makinede arka arkaya, aynı yükle; üç tekrarın medyanı, hata 0:

| Ölçüm | [Önce](../reports/performance/2026-12-30-sf605-once.md) (`58566ad`) | [Sonra](../reports/performance/2026-12-30-sf605-sonra.md) (`2273f9e`) |
|---|---:|---:|
| Servis skoru p50 / p95, tek istemci | 0,9 / 4,8 ms | 2,2 / 6,5 ms |
| Servis skoru p95, en kötü tekrar (hedef ≤ 30 ms) | 5,5 ms | 12,6 ms |
| `POST /transactions` verimi, 10 istemci | 407 işlem/sn | 282 işlem/sn |
| Kafka → alarm p50 / p95, 20 işlem/sn | 23,1 / 37,2 ms | 24,6 / 32,3 ms |
| Detector verimi, 500 işlem birden | 136 işlem/sn | 87 işlem/sn |

Her işlem artık yanıttan önce PostgreSQL'e yazılır; bedeli işlem başına yaklaşık 1,3 ms ve
yaklaşık üçte bir verimdir. Hedef yine tutar. Alarm sayıları iki ölçümde aynıdır. Verim aynı
makinede bile ölçümden ölçüme değişir ("önce" sürümü ilk ölçümde 319 ve 104 işlem/sn vermişti),
bu yüzden farkı yaklaşık kabul edin. İşlem başına disk kullanımı yaklaşık 0,7 KB'tır.

### İş parçacığı değişikliğinden sonra (30 Aralık 2026)

Yukarıdaki "sonra" ölçümünden sonra (#120 incelemesi) skorlama ve veritabanı işleri API'nin
olay döngüsünden çıktı; işlemler tek bir iş parçacığında sırayla işlenir. İki sürüm aynı makinede dönüşümlü ölçüldü (eski,
yeni, yeni, eski). Aradaki diğer değişiklikler (SF-604, SF-606) de farka dahildir. Her hücrede iki ölçümün medyanları var, hata 0:

| Ölçüm | Eski (`2273f9e`): [1](../reports/performance/2026-12-30-thread-once-1.md), [2](../reports/performance/2026-12-30-thread-once-2.md) | Yeni (`4fbaef1`): [1](../reports/performance/2026-12-30-thread-sonra-1.md), [2](../reports/performance/2026-12-30-thread-sonra-2.md) |
|---|---:|---:|
| Servis skoru p95, en kötü tekrar (hedef ≤ 30 ms) | 9,3 / 9,4 ms | 4,1 / 3,0 ms |
| `POST /transactions` p50, tek istemci | 4,2 / 3,8 ms | 4,4 / 4,0 ms |
| `POST /transactions` p95, tek istemci | 9,6 / 7,9 ms | 5,2 / 4,8 ms |
| `POST /transactions` p95, 10 istemci | 59,6 / 49,0 ms | 32,5 / 29,6 ms |
| `POST /transactions` verimi, 10 istemci | 253 / 310 işlem/sn | 338 / 370 işlem/sn |
| Detector verimi, 500 işlem birden | 80 / 87 işlem/sn | 105 / 100 işlem/sn |

Yeni sürüm API'yi yavaşlatmadı: tipik süre aynı, yavaş istekler azaldı, paralel verim arttı.
Detector'da tekrarlar 69 ile 125 arasında değiştiği için oradaki fark kesin sayılmaz.

Raporlarda 10 istemcili "API içinde" süresi yaklaşık 2 ms'den 25 ms'ye çıkmış görünür. Bu bir
yavaşlama değil: istekler artık sıralarını bu sürenin içinde bekliyor, eskiden dışında
bekliyordu. 10 istemcide "istemciden" satırına bakın.

## v2.5.0 sürüm adayı (2 Ocak 2027)

Aynı makinede arka arkaya; üç tekrarın medyanı, hata 0:

| Ölçüm | [`develop`](../reports/performance/2027-01-02-develop.md) (`d520adf`) | [Açık PR'larla birlikte](../reports/performance/2027-01-02-surum-adayi.md) |
|---|---:|---:|
| Servis skoru p95, en kötü tekrar (hedef ≤ 30 ms) | 5,9 ms | 11,6 ms |
| `POST /transactions` p50 / p95, tek istemci | 7,4 / 9,2 ms | 8,2 / 10,5 ms |
| `POST /transactions` verimi, 10 istemci | 212 işlem/sn | 139 işlem/sn |
| Kafka → alarm p50, 20 işlem/sn | 31,2 ms | 28,4 ms |
| Detector verimi, 500 işlem birden | 65 işlem/sn | 71 işlem/sn |

Hedef tutar, ama API'nin paralel verimi üçte bir düşer. Nedeni #183'tür: API her skordan önce
detector'ın kaydettiklerini PostgreSQL'den okur. Detector bunu yapmaz; oradaki fark ölçüm oynamasıdır.

Yukarıdaki 30 Aralık sayılarıyla karşılaştırmayın: makine bugün daha yavaştı. O günün sürümü
(`4fbaef1`) bugün aynı makinede 208–217 işlem/sn verdi, yani `develop` ile aynı.

### 40 dakika sürekli yük (2 Ocak 2027)

Açık PR'larla birlikte, aynı makinede: Kafka'dan saniyede 40, API'den saniyede 1 işlem, toplam
95 bin işlem ve 5.300 alarm. Hata 0. Detector'ın işlem başına ortalaması 19 ms'den 12 ms'ye indi,
yani veri büyüdükçe yavaşlamadı.

| Bellek | Başta | 40 dakika sonra | Sınırı |
|---|---:|---:|---|
| Detector | 240 MB | 357 MB | Hesap geçmişi 7 günlük; 1.000 işlem için yaklaşık 1,2 MB |
| API | 225 MB | 229 MB | |
| Neo4j | 1,0 GB | 1,2 GB | Heap en çok 1 GB, sayfa önbelleği 512 MB |
| Redis | 4 MB | 40 MB | 256 MB; son konumlar 24 saat sonra silinir |
| Kafka | 400 MB | 656 MB | |

Bu kadar veriyle web sayfaları bir saniye civarında açıldı.

## Sonuçlar nasıl okunur

- **ADR 0003 hedefi** (servis skoru p95 ≤ 30 ms) API'nin kendi ölçtüğü süreyle, tek istemcide
  ve en kötü tekrarla karşılaştırılır. Bu süre skora ek olarak alarmın veritabanına yazılmasını
  da içerir, yani hedefin kapsamından biraz geniştir.
- **Hata** başarısız istek, skorsuz yanıt veya kayıp alarmdır. Kara liste kelimesi taşıyan
  işaretçi işlemler mutlaka alarm üretmelidir; gelmeyen alarm böyle sayılır.
- **Toplu gönderimde gecikme** kuyrukta bekleme süresidir ve gönderilen miktarla büyür. Bu
  satırda anlamlı sayı işlem/sn'dir. Detector tek süreçtir ve sırayla işler.
- **Sabit hız** detector'ın veriminin altında kalmalıdır, yoksa bu satır da kuyruğu ölçer.
- İlk tekrar daha yavaştır (Neo4j ve Kafka yeni açılmıştır); bu yüzden medyana bakın.
- Yük üreticisi servislerle aynı bilgisayarda çalışır ve işlemciyi paylaşır.
- **Alarm sayısı sonucu etkiler:** her alarm veritabanına yazılır, alarmlı işlem daha yavaştır.
  Tekrarları karşılaştırırken bu sütunun da benzer olduğuna bakın.
- Hesaplar 20.000'lik bir havuzdan rastgele seçilir. `--accounts 2000` aynı hesapları dakikalar
  içinde tekrar kullanır; model ve halka sorgusu işlemlerin çoğunu işaretler. Bu, yoğun alarm
  altındaki davranışı gösterir; gerçekçi bir alarm oranı değildir.
- Alarmın WebSocket ile tarayıcıya ulaşması ölçülmez.
