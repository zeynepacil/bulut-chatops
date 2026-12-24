# ChatOps Aracı — Slack üzerinden AWS EC2 Yönetimi

> Bulut Bilişim dersi — **Proje 20: ChatOps aracı** (Kategori: DevOps ve otomasyon)<br>
> Öğrenci: **Zeynep AÇIL** — 231118068<br>
> Demo videosu: https://youtu.be/P-oQ_U20xL4<br>
> GitHub: https://github.com/zeynepacil/bulut-chatops

Slack'teki slash komutlarıyla AWS EC2 sanal makineleri **listelenir, başlatılır, durdurulur, yeniden başlatılır ve durumları sorgulanır**. Her komut **rol tabanlı yetkilendirmeden** (RBAC) geçer. Yetkisiz kullanıcılar engellenir ve her deneme denetim kaydına (audit log) yazılır. Botun kendisi de bulutta çalışır: bir EC2 sunucusunda Docker konteyneri olarak. Bütün altyapı tek bir CloudFormation şablonuyla kurulur ve tek komutla silinir.

---

## İçindekiler
1. [Amaç ve kapsam](#1-amaç-ve-kapsam)
2. [Mimari](#2-mimari)
3. [Kullanılan bulut servisleri](#3-kullanılan-bulut-servisleri)
4. [Güvenlik tasarımı](#4-güvenlik-tasarımı)
5. [Komutlar ve roller](#5-komutlar-ve-roller)
6. [Kurulum](#6-kurulum)
7. [Testler](#7-testler)
8. [Sonuçlar ve ölçümler](#8-sonuçlar-ve-ölçümler)
9. [Maliyet analizi](#9-maliyet-analizi)
10. [Sınırlamalar ve geliştirme fikirleri](#10-sınırlamalar-ve-geliştirme-fikirleri)
11. [Kaynakların silinmesi](#11-kaynakların-silinmesi)
12. [Yapay zekâ kullanım beyanı](#12-yapay-zekâ-kullanım-beyanı)

---

## 1. Amaç ve kapsam

**ChatOps**, operasyon işlerinin (sunucu açma/kapama, durum sorgulama vb.) ekibin zaten kullandığı sohbet aracından yapılmasıdır. Faydaları:

- **Görünürlük:** Kimin hangi sunucuyu ne zaman kapattığı herkesin gözü önünde kanalda görülür.
- **Erişim kolaylığı:** Bulut konsoluna giriş yetkisi vermeden, sınırlı ve denetlenen bir yetki verilebilir.
- **Maliyet:** Geliştirme/test makineleri işi bitince tek komutla kapatılır; boşta çalışan makine kalmaz.

Projenin hedefleri (ödev tanımındaki beklenen çıktılarla eşleştirilmiş):

| Hedef | Nerede karşılanıyor |
|---|---|
| Komutla sanal makine açıp kapatan bot | `/vm-start`, `/vm-stop`, `/vm-reboot` — [chatops/slack_bot.py](chatops/slack_bot.py) |
| Durum sorgulama | `/vm-list`, `/vm-status` (durum, IP, çalışma süresi, CloudWatch CPU) |
| Bulut SDK kullanımı | boto3 — [chatops/cloud/aws_ec2.py](chatops/cloud/aws_ec2.py) |
| Rol tabanlı yetkilendirme | [chatops/rbac.py](chatops/rbac.py), [config/rbac.yaml](config/rbac.yaml) + IAM politikası |
| Yetkisiz kullanıcının engellendiği test | [tests/test_service.py](tests/test_service.py) → `test_unauthorized_*` ve canlı demo |

### Neden Slack?
Ödev Slack ya da Discord'a izin veriyor. Discord'a Türkiye'den erişim Ekim 2024'ten beri engelli olduğu için Slack seçildi. Slack'in **Socket Mode** özelliğinde bağlantıyı bot dışarıya doğru açar. Bu sayede botun public URL'ye ya da açık gelen porta ihtiyacı olmaz. Sohbet katmanı iş mantığından ayrı tutulduğu için platform değişikliği yalnızca `slack_bot.py` dosyasını etkiledi.

### Neden eu-north-1 (Stockholm)?
AWS hesabı yeni "proje" yapısıyla açıldı ve proje eu-north-1 bölgesine bağlı. Kodda bölge sabit yazılı değil; `AWS_REGION` ortam değişkeniyle ve CloudFormation'daki `${AWS::Region}` ile belirleniyor. Bu yüzden bölge değişikliği tek bir ayarla yapıldı.

## 2. Mimari

```mermaid
flowchart LR
    subgraph Slack
        U1[Admin] -->|/vm-stop demo-web-1| D[Slack çalışma alanı]
        U2[Yetkisiz kullanıcı] -->|/vm-start ...| D
        D --> AC[#audit kanalı]
    end

    subgraph AWS["AWS hesabı (eu-north-1)"]
        subgraph EC2Host["EC2: chatops-bot-host (etiketsiz)"]
            B[Docker konteyneri<br/>ChatOps bot<br/>slack-bolt + boto3]
        end
        IAM[IAM rolü<br/>en az yetki + etiket koşulu]
        SSM[(SSM Parameter Store<br/>Slack tokenleri - SecureString)]
        CW[CloudWatch Logs<br/>/chatops/bot]
        CWM[CloudWatch Metrics<br/>CPUUtilization]
        EC2API[EC2 API]
        V1[EC2: demo-web-1<br/>ChatOps=true]
        V2[EC2: demo-web-2<br/>ChatOps=true]
        BUD[AWS Budgets<br/>e-posta uyarısı]
    end

    D <-->|Socket Mode WebSocket<br/>giden 443| B
    B -->|token okur| SSM
    B -->|audit + uygulama logları| CW
    B -->|Describe/Start/Stop/Reboot| EC2API
    B -->|CPU okur| CWM
    IAM -. yetki verir .-> B
    EC2API --> V1
    EC2API --> V2
```

### Katmanlar

```
chatops/
├── slack_bot.py     # Sunum katmanı: Slack slash komutları, onay butonları (Socket Mode)
├── service.py       # İş mantığı: yetki kontrolü → bulut çağrısı → denetim kaydı
├── rbac.py          # Rol/izin modeli (sohbet platformundan bağımsız)
├── audit.py         # JSON denetim kaydı (stdout → CloudWatch, dosya, Slack kanalı)
├── config.py        # Ortam değişkenleri, tokenleri SSM'den okuma
└── cloud/
    ├── base.py      # Sağlayıcıdan bağımsız arayüz (CloudProvider)
    └── aws_ec2.py   # AWS uygulaması (boto3)
```

Slack katmanı yalnızca kullanıcı girdisini `Actor` nesnesine çevirip `ChatOpsService`'i çağırır. Bütün kurallar (yetki, etiket kontrolü, hata yönetimi) servis katmanındadır, bu yüzden Slack olmadan test edilebilir. `CloudProvider` arayüzü sayesinde Azure gibi ikinci bir sağlayıcı, bot koduna dokunmadan eklenebilir.

### Bir komutun yolculuğu (`/vm-stop`)

```mermaid
sequenceDiagram
    actor K as Kullanıcı
    participant D as Slack
    participant B as Bot (slack_bot)
    participant S as ChatOpsService
    participant R as RBAC
    participant A as Audit
    participant E as AWS EC2 API

    K->>D: /vm-stop demo-web-1
    D->>B: Slash komutu (kullanıcı ID)
    B-->>D: ack (3 sn içinde)
    B->>S: authorize(actor, vm.stop)
    S->>R: is_allowed?
    alt izin yok
        S->>A: denied
        B-->>D: ⛔ Yetkiniz yok
    else izin var
        B-->>D: ⚠️ Emin misiniz? [Evet] [Vazgeç]
        K->>D: Evet
        B->>S: stop_vm (onaylayan = komutu yazan mı? 60 sn geçti mi?)
        S->>E: DescribeInstances (etiket kontrolü)
        S->>E: StopInstances
        Note over E: IAM: yalnızca ChatOps=true etiketliye izin
        S->>A: success
        B-->>D: ⏹️ durduruluyor (running → stopping)
        B->>S: wait_for_state(stopped)
        S->>E: waiter (5 sn aralıkla)
        B-->>D: ✅ artık stopped (xx.x sn)
    end
```

## 3. Kullanılan bulut servisleri

| Servis | Ne için | Neden bu seçim |
|---|---|---|
| **Amazon EC2** | Yönetilen demo makineler + botun çalıştığı sunucu | Projenin konusu sanal makine yönetimi. t3.micro ücretsiz katmana uygun. |
| **AWS IAM** | Botun AWS yetkileri (instance rolü) | Erişim anahtarı yok, kimlik bilgileri otomatik dönüyor. Etiket koşuluyla en az yetki. |
| **SSM Parameter Store** | Slack tokenlerini şifreli saklama | SecureString (KMS ile şifreli), standart parametre ücretsiz. |
| **SSM Session Manager** | Sunucuya bağlanma | SSH portu açmaya gerek yok. |
| **CloudWatch Logs** | Uygulama ve denetim logları | Docker `awslogs` sürücüsüyle ek ajan gerekmeden. 14 gün saklama. |
| **CloudWatch Metrics** | `/vm-status` içinde CPU kullanımı | EC2 temel izleme ücretsiz. |
| **CloudFormation** | Tüm altyapıyı koddan kurma/silme | Tek komutla kurulum ve silme, ek araç gerekmiyor. |
| **AWS Budgets** | Bütçe uyarısı (aylık 10 USD, e-posta) | Ödev şartı; ilk 2 bütçe ücretsiz. Konsoldan elle kuruldu, çünkü CloudFormation eu-north-1'de Budgets kaynağını desteklemiyor. |
| **Slack API (Bolt, Socket Mode)** | Sohbet arayüzü | WebSocket bağlantısı **dışarı doğru** açılıyor; public URL ya da açık port gerekmiyor. Ücretsiz Slack planında çalışıyor. |

## 4. Güvenlik tasarımı

Katmanlı savunma: bir katman hata yapsa bile bir sonraki katman korur.

1. **Varsayılan reddet (RBAC):** `rbac.yaml`'da eşleşmesi olmayan kullanıcının hiçbir izni yoktur. Roller, değiştirilemeyen Slack kullanıcı ID'sine bağlanır; görünen ada bağlanmaz. Hatalı yapılandırma (tanımsız izin/rol) bot açılırken hata verir.
2. **Etiket koruması (uygulama):** Bot yalnızca `ChatOps=true` etiketli makineleri listeler ve yönetir. Bot sunucusu etiketsizdir, yani bot kendini kapatamaz. Admin bile etiketsiz makineye dokunamaz.
3. **Etiket koruması (IAM):** Aynı kural IAM politikasında da var (`aws:ResourceTag/ChatOps = true`). Kodda bir hata olsa bile AWS isteği reddeder.
4. **En az yetki:** Botun rolünde `TerminateInstances`, `RunInstances`, IAM ya da S3 yetkisi yok.
5. **Gizli bilgi yok:** Slack tokenleri kodda ve imajda değil, SSM SecureString'de. AWS erişimi instance rolüyle, anahtarsız. `.env` git'e girmiyor.
6. **Gelen port yok:** Bot sunucusunun güvenlik grubunda hiç inbound kural yok. Yönetim Session Manager ile yapılıyor.
7. **Onay adımı:** `/vm-stop` iki aşamalı: butonla onay gerekiyor ve onayı yalnızca komutu yazan kişi verebiliyor, 60 sn sonra geçersiz oluyor.
8. **Denetim kaydı:** Her deneme (başarılı, reddedilen, hatalı) kullanıcı ID'siyle CloudWatch Logs'a ve isteğe bağlı bir Slack `#audit` kanalına yazılıyor.
9. **Konteyner:** Root olmayan kullanıcıyla (`uid 10001`) çalışıyor.

## 5. Komutlar ve roller

| Komut | Açıklama | Gerekli izin | viewer | operator | admin |
|---|---|---|:-:|:-:|:-:|
| `/chatops-help` | Komut listesi | — | ✅ | ✅ | ✅ |
| `/chatops-whoami` | Rol ve izinleriniz | — | ✅ | ✅ | ✅ |
| `/vm-list` | Yönetilen makineler | `vm.list` | ✅ | ✅ | ✅ |
| `/vm-status <vm>` | Durum, IP, uptime, CPU | `vm.status` | ✅ | ✅ | ✅ |
| `/vm-start <vm>` | Başlat + hazır olana kadar izle | `vm.start` | ⛔ | ✅ | ✅ |
| `/vm-stop <vm>` | Onaylı durdurma | `vm.stop` | ⛔ | ✅ | ✅ |
| `/vm-reboot <vm>` | Yeniden başlat | `vm.reboot` | ⛔ | ✅ | ✅ |
| `/chatops-audit [adet]` | Son denetim kayıtları | `audit.read` | ⛔ | ⛔ | ✅ |

`<vm>` parametresi makine adını (Name etiketi) ya da instance ID'sini kabul eder. Adlar `/vm-list` ile görülebilir. Slack'in yerleşik komutlarıyla çakışmasın diye genel komutlar `chatops-` önekiyle adlandırıldı.

## 6. Kurulum

### 6.1 Ön koşullar
- AWS hesabı, [AWS CLI](https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html) (`brew install awscli`) ve `aws login --region eu-north-1` (anahtarsız, süreli oturum) ya da `aws configure`
- Python 3.9+ (yerel geliştirme), Docker (isteğe bağlı)
- Bir Slack çalışma alanı (ücretsiz plan yeterli, <https://slack.com/get-started>)

### 6.2 Slack uygulamasını oluşturma
1. <https://api.slack.com/apps> → **Create New App** → **From an app manifest** → çalışma alanınızı seçin → [slack/manifest.yaml](slack/manifest.yaml) içeriğini yapıştırın → **Create**.
2. **Basic Information → App-Level Tokens → Generate Token**: `connections:write` kapsamını ekleyin. Oluşan `xapp-...` tokenini kopyalayın (**App Token**).
3. **Install App → Install to Workspace**. Oluşan `xoxb-...` tokenini kopyalayın (**Bot Token**). Tokenleri kimseyle paylaşmayın.
4. Slack'te profilinize tıklayın → **Profil → ⋮ → Üye kimliğini kopyala** (`U...`). [config/rbac.yaml](config/rbac.yaml) içindeki `U00000000` yerine bu kimliği yazın. Test için ikinci bir hesap davet edin ve onu listeye **eklemeyin** (yetkisiz kullanıcı).
5. İsteğe bağlı: bir `#audit` kanalı açın, `/invite @chatops` ile botu kanala ekleyin. Kanal ID'sini kanal adı → **Kanal ayrıntıları** sayfasının en altından kopyalayın (`C...`).

### 6.3 Yerel çalıştırma (geliştirme)
```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env          # iki Slack tokenini girin
pytest                        # testler AWS'ye dokunmaz (moto)
python -m chatops             # bot çevrim içi olur
```
Yerelde çalıştırırken AWS kullanıcınıza [infra/local-dev-policy.json](infra/local-dev-policy.json) politikasını verin.

### 6.4 Bulutta çalıştırma (asıl kurulum)
```bash
export AWS_REGION=eu-north-1
REPO_URL=https://github.com/<kullanici>/<repo>.git \
AUDIT_CHANNEL_ID=<audit-kanal-id> \
./scripts/deploy.sh
```
Betik iki tokeni gizli olarak sorar, SSM'ye yazar ve CloudFormation stack'ini kurar. Bot sunucusu açılışta depoyu klonlar, imajı oluşturur ve konteyneri başlatır. Bot 2-3 dakika içinde çevrim içi olur.

> Not: Sunucu depoyu `git clone` ile çektiği için depo **herkese açık** olmalıdır.

Sorun giderme: CloudWatch → Log groups → `/chatops/bot`. Sunucuya bağlanmak için EC2 → instance → **Connect → Session Manager**, ardından `sudo docker logs chatops-bot`.

## 7. Testler

```bash
pytest
```

Testler [moto](https://github.com/getmoto/moto) ile EC2'yi bellekte taklit eder. Gerçek hesaba dokunmazlar ve maliyetleri yoktur. GitHub Actions ([.github/workflows/ci.yml](.github/workflows/ci.yml)) her push'ta lint, test ve Docker build çalıştırır.

| Test dosyası | Kapsam |
|---|---|
| `tests/test_rbac.py` | Varsayılan reddet, roller, ID'ye bağlı yetki, hatalı yapılandırma |
| `tests/test_aws_provider.py` | Etiket filtresi, ad/ID çözümleme, etiketsiz makine koruması, başlat/durdur |
| `tests/test_service.py` | **Yetkisiz kullanıcı engelleme**, operatör işlemleri, denetim kaydı |
| `tests/test_slack_bot.py` | Onayı yalnızca komutu yazan verebilir, onay süresi, komut kayıtları |

Ödevin istediği **"yetkisiz kullanıcının engellendiği test"** şudur: `test_unauthorized_user_cannot_stop_vm`. Bu test, yetkisi olmayan kullanıcının `stop` komutunun reddedildiğini, makinenin **hâlâ running** kaldığını ve denemenin `denied` olarak kaydedildiğini doğrular.

Yerel çalıştırma sonucu (aynı testler her push'ta GitHub Actions'ta da çalışır):
```
$ python -m pytest -q
39 passed in 33.59s
```

## 8. Sonuçlar ve ölçümler

Ölçümler 24.12.2026'da, AWS'ye kurulu bot üzerinden canlı denemelerle alındı. Süreler CloudWatch Logs'taki denetim kayıtlarının zaman damgalarından hesaplandı: komut kaydı (`vm.start` / `vm.stop`) ile bekleme kaydı (`vm.wait.running` / `vm.wait.stopped`) arasındaki fark.

| İşlem | Deneme sayısı | Ortalama süre | Min / Maks |
|---|---|---|---|
| `/vm-start` → running | 7 | 5,6 sn | 5,6 / 5,7 sn |
| `/vm-stop` (onaydan sonra) → stopped | 4 | 19,6 sn | 15,8 / 26,0 sn |
| Yetkisiz komutun reddi (`denied`) | 3 | anında; makine durumu değişmedi | – |
| Etiketsiz makineyi durdurma (`not_managed`) | 2 | anında; AWS'ye istek gitmedi | – |

**Yorum:**
- Başlatma süreleri neredeyse sabit, çünkü bot durumu 5 saniyede bir sorguluyor (boto3 waiter, `Delay=5`). Yani ölçüm çözünürlüğü 5 sn. Gerçek geçiş daha kısa olabilir. Ayrıca *running*, EC2'nin makineyi çalışır saydığı an. İşletim sisteminin tam açılması birkaç saniye daha sürer.
- Durdurma, başlatmadan belirgin şekilde uzun (ortalama ~20 sn), çünkü EC2 işletim sistemini düzgünce kapatıp diskten ayırıyor.
- `/vm-list` ve `/vm-status` yanıtları gözle anında geldi. Bu süreler ayrıca ölçülmedi.
- Yetkisiz 3 denemenin üçü de `denied` olarak kaydedildi ve makinelerin durumu değişmedi.

### Demo senaryoları ve ekran görüntüleri
| Senaryo | Sonuç | Ekran görüntüsü |
|---|---|---|
| Admin `/chatops-whoami`, `/vm-list`, `/vm-status`, `/vm-stop` + onay | roller ve 2 makine listelendi, demo-web-1 20,6 sn'de stopped | [whoami-list-status-stop.png](docs/screenshots/whoami-list-status-stop.png) |
| AWS EC2 konsolu | demo-web-1 *Durduruldu*, diğerleri *Çalışıyor* | [ec2-console.png](docs/screenshots/ec2-console.png) |
| Admin `/vm-start demo-web-1`, `/vm-stop chatops-bot-host` | 5,3 sn'de running; bot sunucusu 🚫 yönetilmiyor | [start-not-managed.png](docs/screenshots/start-not-managed.png) |
| Rolü olmayan ikinci hesap `/vm-start demo-web-1` | ⛔ Yetkiniz yok (`vm.start` izni gerekli) | [denied.png](docs/screenshots/denied.png) |
| `/chatops-audit` | tüm denemeler, `denied` dahil, listelendi | [audit-command.png](docs/screenshots/audit-command.png) |
| `#audit` kanalı | bot her olayı kanala otomatik yazdı | [audit-channel.png](docs/screenshots/audit-channel.png) |
| Durdurulurken başlatma (hata durumu) | bkz. Bölüm 10 | [stop-start-race.png](docs/screenshots/stop-start-race.png) |

![Yetkisiz kullanıcı engellendi](docs/screenshots/denied.png)

## 9. Maliyet analizi

eu-north-1 (Stockholm) on-demand fiyatlarıyla **yaklaşık** aylık maliyet (fiyatları [AWS Pricing Calculator](https://calculator.aws/)'dan doğrulayın; ücretsiz katman/kredi varsa fiili tutar daha düşük olur):

| Kalem | Hesap | Aylık (USD) |
|---|---|---|
| Bot sunucusu t3.micro (7/24) | ~0,012 $/sa × 730 sa | ~8,8 |
| Bot sunucusu genel IPv4 | 0,005 $/sa × 730 sa | ~3,6 |
| EBS gp3 8 GB × 3 makine | ~0,095 $/GB-ay × 24 GB | ~2,3 |
| Demo makineler (yalnızca çalıştıkları süre) | günde 1 sa × 2 makine | ~0,8 |
| CloudWatch Logs | < 100 MB | ~0,1 |
| SSM Parameter Store (standart), Budgets, IAM | ücretsiz | 0 |
| **Toplam** | | **~15** |

**Fiili harcama:** Cost Explorer'a göre 1–24 Aralık 2026 arası kullanım **0,19 USD**. Bu tutarın tamamı AWS'nin yeni hesaplara verdiği ücretsiz kredilerden düşüldü, yani **net ödeme 0 USD**. Tutarın tahminden çok düşük olmasının nedenleri:
- Kaynaklar 21 Aralık'ta kuruldu, yani ay boyunca değil yalnızca birkaç gün çalıştı.
- Çalışılmayan saatlerde `scripts/pause.sh` ile üç makine de durduruldu.
- Hesap ücretsiz plandaydı ve t3.micro saatleri ücretsiz katman kapsamına girdi.

Cost Explorer verileri yaklaşık 24 saat gecikmeli güncellenir, bu yüzden son günün harcaması tutara henüz yansımamış olabilir. Ayrıca aylık 10 USD'lik bir **AWS Budgets** uyarısı kuruldu (My Monthly Cost Budget).

**Tasarruf yorumu:** Bir t3.micro'yu mesai dışında (günde 14 saat + hafta sonu) kapalı tutmak çalışma süresini ayda ~730 saatten ~220 saate düşürür. Bu da hesaplama maliyetinde yaklaşık %70 tasarruf demek. ChatOps bu kapatma/açma işini konsola girmeden saniyeler içinde yaptırdığı için tasarrufu pratikte uygulanabilir kılar. Botun kendi maliyeti daha da düşürülebilir: t4g.nano (ARM) ya da Socket Mode yerine HTTP endpoint + Lambda.

## 10. Sınırlamalar ve geliştirme fikirleri
- RBAC yapılandırması depoda dosya olarak duruyor. Değişiklik yeniden dağıtım gerektiriyor (geliştirme: DynamoDB ya da SSM'den okumak).
- Denetim kaydının "son N kayıt" kısmı bellekte tutuluyor ve bot yeniden başlarsa sıfırlanıyor. Kalıcı kopya CloudWatch Logs'ta.
- **Durdurulurken başlatma:** Bir makine *stopping* durumundayken `/vm-start` gönderilirse AWS isteği reddeder (`IncorrectInstanceState`). Bot bu hatayı kullanıcıya doğru iletiyor. Ancak canlı testte şu da görüldü: durdurma onaylandıktan hemen sonra başlatma gelirse, durdurma için bekleyen iş parçacığı makinenin *pending* durumuna geçtiğini görüp "300 sn içinde stopped durumuna geçmedi" diye yanıltıcı bir mesaj yazdı (bkz. [stop-start-race.png](docs/screenshots/stop-start-race.png)). Makine durumu bozulmadı, yalnızca mesaj yanlıştı. Çözüm: başlatmadan önce durumu kontrol edip *stopping* ise "önce durmasını bekleyin" demek ve bekleme hatasında gerçek durumu yazmak.
- Tek sağlayıcı (AWS). `CloudProvider` arayüzü Azure (`azure-mgmt-compute`) eklemeye hazır.
- Geliştirme fikirleri: zamanlanmış otomatik kapatma (`/vm-schedule`), CPU'ya göre boşta kalan makine uyarısı, iki kişi onayı (four-eyes) gerektiren kritik işlemler.

## 11. Kaynakların silinmesi
Çalışılmayan saatlerde makineleri silmeden durdurmak için:
```bash
./scripts/pause.sh    # 3 makineyi durdurur (işlem ücreti durur, yalnızca disk ücreti kalır)
./scripts/resume.sh   # bot sunucusunu açar; demo makineler Slack'ten /vm-start ile açılır
```
Proje tamamen bittiğinde ise:
```bash
./scripts/destroy.sh
```
CloudFormation stack'i (3 EC2 makine, IAM rolü, güvenlik grubu, log grubu) ve SSM parametreleri silinir. Bütçe uyarısı ücretsizdir; istenirse Budgets konsolundan silinebilir. Ardından EC2 konsolunda makine kalmadığını ve Billing'de yeni harcama oluşmadığını kontrol edin.

## 12. Yapay zekâ kullanım beyanı

Bu projede **Claude (Anthropic) / Claude Code** yoğun olarak kullanılmıştır:
- **Yapay zekânın yaptıkları:** proje tasarımı ve teknoloji seçimi önerileri; bot, servis, RBAC, denetim kaydı ve AWS kodunun yazılması; birim testleri; CloudFormation şablonu ve kurulum betikleri; GitHub Actions yapılandırması; bu raporun yazılması. Ayrıca canlı kurulumda çıkan hataların (bölge kısıtı, desteklenmeyen Budgets kaynağı, VPC parametresi, hatalı varsayılan değer) teşhisi ve düzeltilmesi. Commit'ler de öğrencinin isteğiyle Claude Code tarafından, iş yapıldığı gerçek zamanlarda atıldı.
- **Öğrencinin yaptıkları:** proje gereksinimlerinin belirlenmesi; Slack çalışma alanının ve uygulamasının oluşturulması; AWS hesabının açılması, bütçe uyarısının kurulması ve dağıtım komutlarının çalıştırılması; iki hesapla canlı testler; ekran görüntüleri; demo videosunun çekilmesi ve seslendirilmesi. Kod, yapay zekânın hazırladığı açıklamalar üzerinden öğrenci tarafından incelenip öğrenildi.
- Ölçüm sonuçları ve maliyet rakamları gerçek AWS ve Slack verilerinden alınmıştır, yapay zekâ tarafından uydurulmamıştır.
