# Sprint 6 kabul testi (SF-610)

`docs/SPRINT6_PLAN.md` §7'deki kapıları demo adresinde sırayla dener. Yığını başlatma, hesaplar
ve kapatma [`DEMO_TAILSCALE.md`](DEMO_TAILSCALE.md) belgesindedir. Sprint 5'in kapıları
[`SPRINT5_DEMO.md`](SPRINT5_DEMO.md) ile aynen geçerlidir.

Komutlar PowerShell içindir ve repo kökünde çalıştırılır. `<adres>`, `funnel.ps1` komutunun
yazdığı adrestir. Funnel açmadan prova için `.\scripts\funnel.ps1 -LocalOnly` kullanın ve §2'de
adres yerine `http://caddy:8088` yazın.

```powershell
$composeFiles = @('-f', 'docker-compose.yml', '-f', 'deploy/funnel/compose.funnel.yml')
```

## 1. Hazırlık

1. Model paketi `models/fraud/current/` altında; admin, analist ve viewer hesapları açık.
2. **Aynı ağdan 30'dan fazla kişi tam aynı anda girecekse** `.env` içinde sınırı kişi sayısının
   üstüne çıkarın, sonra yığını yeniden başlatın:

   ```
   SENTINELFLOW_RATE_LIMIT_LOGIN_FAILURES=40
   ```

   Varsayılan sınır 10'dur; aynı anda gelen girişler kısa süre sıra bekler. Provada 30 kişi
   varsayılan sınırla girdi (en uzunu 2 saniye), 60 kişinin 29'u `429` aldı.

## 2. Betikle denenen kapılar

```powershell
$cred = Get-Credential -UserName viewer -Message 'Viewer demo hesabı'
$env:CHECK_PASSWORD = $cred.GetNetworkCredential().Password
docker compose @composeFiles exec -T -e CHECK_PASSWORD api python scripts/acceptance_check.py --base https://<adres> --people 15
Remove-Item Env:CHECK_PASSWORD
```

| Satır | Ne denenir |
|---|---|
| `closed endpoints` | `/metrics`, `/docs`, `/openapi.json` `404`, kayıt `403` |
| `live stream needs a login` | Tokensız ve geçersiz token'lı bağlantı hiçbir alarm almadan `4408` ve `4401` koduyla kapanır |
| `15 people sign in together` | Aynı adresten aynı anda 15 doğru giriş |
| `wrong passwords are limited` | Hatalı girişler sonunda `429` ve `Retry-After` |

Dört satır da `[ OK ]` olmalıdır. Son satır bu adresin giriş hakkını bitirir: **aynı ağdan
kimse yaklaşık bir dakika giriş yapamaz**, doğru parolayla da. Betiği demodan önce çalıştırın.

## 3. Tarayıcıda denenen kapılar

1. **Canlı detector alarmı.** İki tarayıcıda analist ve viewer hesabıyla panoyu açın, sonra
   Kafka'ya işlem gönderin. Alarmlar iki panoya da sayfa yenilenmeden düşer.

   ```powershell
   docker compose @composeFiles run --rm --no-deps detector python -m sentinelflow.generator.main --no-dashboard -b 20 -m 4 -d 0.5 -f 0.3 -k kafka:29092 -t transactions
   ```

2. **Kullanıcı yönetimi.** Admin, **Kullanıcılar** sayfasından yeni bir analist açar; hesap
   giriş yapar. Admin hesabı kapatır; açık oturum düşer ve hesap bir daha giriş yapamaz.
3. **Hatalı giriş.** Birkaç yanlış paroladan sonra aynı ağdaki başka bir cihaz normal giriş
   yapabilir. Sınıra ulaşılırsa sayfa ne kadar bekleneceğini yazar.

## 4. Hesap geçmişi yeniden başlatmaya dayanır

Önce yeniden başlatıp yüklenen işlem sayısını not edin, 20 işlem gönderin, sonra bir daha
yeniden başlatın:

```powershell
docker compose @composeFiles restart api detector
docker compose @composeFiles logs --since 2m api detector | Select-String 'Account history loaded'
docker compose @composeFiles run --rm --no-deps detector python -m sentinelflow.generator.main --no-dashboard -b 20 -m 1 -f 0.3 -k kafka:29092 -t transactions
docker compose @composeFiles restart api detector
docker compose @composeFiles logs --since 1m api detector | Select-String 'Account history loaded'
```

API ve detector aynı sayıyı yazar ve ikinci sayı birinciden 20 fazladır. Uzun süredir sessiz bir
hesap yeniden işlem yaparsa eski işlemleri pencereden çıkar, o zaman fark 20'den az olabilir.
Tablodaki satır sayısı daha büyük olabilir: her hesabın kendi son işleminden önceki 7 gün yüklenir.

## 5. Performans

[`PERFORMANCE.md`](PERFORMANCE.md) §Çalıştırma, betiği yazan kişiden **başka birinin**
bilgisayarında ve demo bilgisayarında. Oluşan rapor `reports/performance/` altına eklenir.

## 6. Kabul kaydı

"Yerel prova" sütunu 2 Ocak 2027'de bulutta, sürüme girecek bütün PR'lar birleştirilmiş halde,
Funnel'ın arkasındaki Caddy (8088) üzerinden, Funnel açılmadan denendi. İmajlar `Dockerfile` ile
değil aynı kod, Python 3.11 ve Node 22 ile hazırlandı. Web tarafı Chromium ile denendi.
Son sütunu testi demo adresinde yapan kişi doldurur.

| Kapı | Yerel prova | Demo adresi |
|---|---|---|
| Eski kimlik bilgileri reddediliyor (plan §5 listesi) | Denenmedi | |
| Şema değiştiyse yedekten yükseltme testi | Geçti: dolu bir v2.4.0 kurulumu (88 alarm, 4 vaka, 3 hesap) belgedeki adımlarla yükseltildi; sayılar aynı kaldı, bütün sayfalar açıldı | |
| `/metrics`, `/docs` `404`; kayıt `403` | Geçti | |
| Tokensız ve geçersiz token'lı akış alarm almıyor | Geçti | |
| Detector alarmı analist ve viewer'a canlı geliyor | Geçti: iki tarayıcıda sayfa yenilenmeden aynı alarmlar | |
| Yeni analist giriş yapıyor, kapatılınca yapamıyor | Geçti: açık oturum düştü, giriş "Hesabınız kapalı" dedi | |
| Geçmiş yeniden başlatmadan sonra yerinde | Geçti: API ve detector 80, 20 işlemden sonra 100 yazdı | |
| Hatalı girişler `429` alıyor | Geçti | |
| Aynı anda 15 doğru giriş | Sınır 10: 15 kişi girdi (30 kişi: #129) | |
| Birkaç hatalı girişten sonra aynı ağdan normal giriş | Sınır 10: 3 hatadan sonra geçti; 10 hatadan sonra yaklaşık 1 dakika kapalı, sayfa kalan süreyi yazıyor | |
| Performans betiği ikinci bir bilgisayarda | Denenmedi | |
| CI yeşil | | |
| `lightgbm` ve `pillow` istisnaları | 2 Ocak 2027: `pillow` 13.1.0 ile düzeldi, istisnası kalktı (#193). `lightgbm` için düzeltilmiş sürüm yok, istisnası duruyor | |
| Web'in canlıya giden paketlerinde bilinen açık yok | #135 ile 0 açık (öncesinde 11) | |

## 7. Sürüm (v2.5.0)

Kapılar geçtikten sonra, depo sahibinin onayıyla:

1. `lightgbm` için düzeltilmiş sürüm var mı yeniden bakılır (`.github/workflows/ci.yml`).
2. Sürüme girecek PR'lar birleşir. **Sürüm hazırlığı PR'ı en son birleşir**: sürüm numarasını
   yükseltir ve `CHANGELOG.md`'deki `Unreleased` bölümünü `2.5.0` yapar. `CHANGELOG.md`'deki
   tarih yayın gününe çevrilir.
3. `develop` → `main` PR'ı, `v2.5.0` etiketi ve GitHub Release.
4. Demo parolaları değiştirilir, Funnel kapatılır.

**v2.4.1 yayımlanmadı.** `main` hâlâ v2.4.0'dadır ve `.env` ile `demo-accounts.txt` orada
duruyor. v2.5.0, 2.4.1'in değişikliklerini de `main`'e taşır ve bu iki dosyayı oradan siler. Bu yüzden:

- Plan §5'teki kimlik bilgisi listesi v2.5.0'dan önce tamamlanır.
- Yerelde `main`'e geçmeden veya güncellemeden önce `.env` yedeklenir; git bu dosyayı siler.

**Demo bilgisayarındaki `.env`:** `CIRCULAR_TRANSACTION_MAX_DEPTH=6` yazıyorsa 5 yapılır. Bu ayar
v2.5.0 ile çalışmaya başlar ve 6 her işlemin halka kontrolünü yavaşlatır.
