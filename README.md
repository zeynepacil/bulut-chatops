# ChatOps Aracı — Slack üzerinden AWS EC2 Yönetimi

> Bulut Bilişim dersi — **Proje 20: ChatOps aracı** (Kategori: DevOps ve otomasyon)
> Öğrenci: `<Ad Soyad>` — `<Öğrenci No>`
> Demo videosu: `<YouTube liste dışı / Drive linki>`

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

<!-- TODO: pytest çıktısının ekran görüntüsünü ekleyin -->
![pytest sonucu](docs/screenshots/pytest.png)

## 8. Sonuçlar ve ölçümler

> TODO: Aşağıdaki tabloyu kendi canlı denemelerinizle doldurun. Bot, başlatma ve durdurma sürelerini mesajda kendisi gösterir ("✅ artık running (xx.x sn)"). Her işlemi en az 5 kez tekrarlayıp ortalama alın.

| İşlem | Deneme sayısı | Ortalama süre | Min / Maks |
|---|---|---|---|
| `/vm-list` yanıt süresi | | | |
| `/vm-start` → running | | | |
| `/vm-stop` → stopped | | | |
| Yetkisiz komutun reddi | | | |

### Demo senaryoları ve ekran görüntüleri
| Senaryo | Beklenen | Ekran görüntüsü |
|---|---|---|
| Admin `/vm-list` | 2 makine listelenir | `docs/screenshots/vm-list.png` |
| Operatör `/vm-stop demo-web-1` + onay | stopped, süre gösterilir | `docs/screenshots/vm-stop.png` |
| AWS Konsolu | demo-web-1 *Stopped* | `docs/screenshots/console-stopped.png` |
| Rolü olmayan kullanıcı `/vm-start` | ⛔ Yetkiniz yok | `docs/screenshots/denied.png` |
| Admin `/vm-stop chatops-bot-host` | 🚫 yönetilmiyor | `docs/screenshots/not-managed.png` |
| `/chatops-audit` ve `#audit` kanalı | tüm denemeler listelenir | `docs/screenshots/audit.png` |
| CloudWatch Logs | JSON denetim satırları | `docs/screenshots/cloudwatch-logs.png` |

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

**Fiili harcama:** <!-- TODO: Billing → Bills ya da Cost Explorer ekran görüntüsü ve gerçek tutar --> `docs/screenshots/billing.png`

**Tasarruf yorumu:** Bir t3.micro'yu mesai dışında (günde 14 saat + hafta sonu) kapalı tutmak çalışma süresini ayda ~730 saatten ~220 saate düşürür. Bu da hesaplama maliyetinde yaklaşık %70 tasarruf demek. ChatOps bu kapatma/açma işini konsola girmeden saniyeler içinde yaptırdığı için tasarrufu pratikte uygulanabilir kılar. Botun kendi maliyeti daha da düşürülebilir: t4g.nano (ARM) ya da Socket Mode yerine HTTP endpoint + Lambda.

## 10. Sınırlamalar ve geliştirme fikirleri
- RBAC yapılandırması depoda dosya olarak duruyor. Değişiklik yeniden dağıtım gerektiriyor (geliştirme: DynamoDB ya da SSM'den okumak).
- Denetim kaydının "son N kayıt" kısmı bellekte tutuluyor ve bot yeniden başlarsa sıfırlanıyor. Kalıcı kopya CloudWatch Logs'ta.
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

> TODO: Kendi kullanımınıza göre düzenleyin. Dürüst ve somut olun.

Bu projede **Claude (Anthropic, Claude Code)** kullanılmıştır:
- Proje iskeleti, bot/servis/RBAC kodunun ilk taslağı, birim testleri, CloudFormation şablonu ve bu raporun taslağı yapay zekâ yardımıyla oluşturulmuştur.
- Slack uygulamasının oluşturulması, AWS hesabında kurulum, canlı testler, ölçümler, ekran görüntüleri ve maliyet verileri öğrenci tarafından yapılmıştır.
- Öğrenci kodun tamamını okuyup çalıştırmış, `<kendi yaptığınız değişiklikleri yazın>` kısımlarını kendisi değiştirmiştir.
