# Demo videosu planı (8–10 dk, kendi sesinizle)

Hazırlık: 2 Slack hesabı (biri admin, biri rbac.yaml'da olmayan "yabancı"), AWS konsolu açık (EC2 + CloudWatch), VS Code açık.

| Süre | Bölüm | Ekranda | Anlatılacak |
|---|---|---|---|
| 0:00–1:00 | Giriş | README başlığı | ChatOps nedir, projenin amacı |
| 1:00–2:30 | Mimari | README'deki mermaid diyagramı | Slack ↔ bot (EC2/Docker) ↔ EC2 API; SSM, IAM, CloudWatch'un rolü; neden açık port yok |
| 2:30–4:30 | **Kod açıklama** (zorunlu) | `service.py` → `_guarded`, `rbac.py` → `permissions_of`, `aws_ec2.py` → `_resolve` | Yetki → bulut çağrısı → audit akışı; etiket kontrolü; IAM koşulu (`cloudformation.yaml` ControlOnlyTaggedInstances) |
| 4:30–7:00 | Canlı demo | Slack + AWS konsolu yan yana | `/chatops-whoami`, `/vm-list`, `/vm-status demo-web-1`, `/vm-stop demo-web-1` → onay → konsolda Stopped, `/vm-start` → süre mesajı |
| 7:00–8:00 | **Yetkisiz kullanıcı** | 2. hesap | `/vm-start` → ⛔; admin `/vm-stop chatops-bot-host` → 🚫; `/chatops-audit` ve `#audit` kanalında kayıtlar |
| 8:00–9:00 | Bulut kaynakları | CloudFormation stack, CloudWatch Logs `/chatops/bot`, SSM parametresi, Budgets | Kaynaklar nerede, loglar nasıl görünüyor |
| 9:00–10:00 | Test + maliyet + kapanış | Terminalde `pytest`, GitHub Actions yeşil, maliyet tablosu | Ölçüm sonuçları, maliyet, silme komutu |

Görüşmede gelebilecek sorular için hazırlık:
- *Neden Slack?* → Discord'a Türkiye'den erişim engelli. Socket Mode bağlantısı dışarı doğru, public endpoint gerekmiyor.
- *Bot sunucusu çökerse ne olur?* → Komutlar yanıtsız kalır ama makineler etkilenmez. `--restart unless-stopped` ile konteyner kendini yeniden başlatır. Loglar CloudWatch'ta kalır.
- *Token sızarsa?* → Slack'ten token yenilenir, SSM güncellenir. Saldırgan yine de yalnızca etiketli makineleri açıp kapatabilir (IAM koşulu), silemez.
- *rbac.yaml'da hata olursa?* → Bot açılışta doğrulama hatası verir. Eşleşmesi olmayan kullanıcı her zaman reddedilir.
