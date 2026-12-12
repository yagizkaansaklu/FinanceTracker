<p align="center">
  <img src="finance_tracker/assets/logo_256.png" alt="FinanceTracker Logo" width="88" height="88" />
</p>

<h1 align="center">FinanceTracker</h1>

<p align="center">
  Windows 11 masaüstünüz için sade, hızlı, düşük kaynak tüketimli canlı döviz, altın ve gümüş takip aracı.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Platform-Windows%2010%20%2F%2011-0B0C0E?style=flat-square&logo=windows11&logoColor=DEB853" alt="Windows" />
  <img src="https://img.shields.io/badge/S%C3%BCr%C3%BCm-v1.0.1-0B0C0E?style=flat-square&color=DEB853" alt="Version" />
  <img src="https://img.shields.io/badge/RAM-~17%20MB-0B0C0E?style=flat-square&color=30C87D" alt="RAM" />
  <img src="https://img.shields.io/badge/Lisans-MIT-0B0C0E?style=flat-square&color=848B98" alt="License" />
</p>

---

## Nedir?

**FinanceTracker**, masaüstünüzde kalabalık yapmadan ve sisteminizi yormadan güncel Türkiye piyasa verilerini (Alış, Satış ve Günlük Değişim %) anlık takip etmenizi sağlayan minimalist bir masaüstü finans aracıdır.

- **Canlı Türkiye Piyasası:** ABD Doları (USD), Euro (EUR), Sterlin (GBP), Gram Altın, Has Altın, Çeyrek / Yarım / Tam / Cumhuriyet / Ata Altın, 22-18-14 Ayar Altın, Gram Gümüş, Ons Altın ve daha fazlası.
- **Saf Obsidyen & Minimal Tasarım:** Koyu antrasit/obsidyen zemin, altın vurgu, açık/koyu tema geçişi, 8 hazır palet, özel renk paleti seçici ve isteğe bağlı bulanık cam (Acrylic Blur) efekti.
- **Akıllı Pencere Deneyimi:** Çoklu ekran desteği, `220×120` boyutuna kadar esnek küçültme, otomatik yazı ölçekleme, taşma olduğunda pürüzsüz dikey kaydırma ve az kurda boşluksuz hizalama.
- **Masaüstüne Sabitleme & Win+D Koruması:** Raptiyeliyken daima masaüstünde (diğer uygulamaların en altında) kalır, yanlışlıkla taşınmayı kilitler ve `Win+D` yapıldığında kaybolmaz; raptiyesizken sistem tepsisine gizlenir ve `Ctrl+Alt+K` ile anında geri döner.
- **Düşük Bellek & Güvenlik:** Yaklaşık **17 MB** özel RAM kullanımı, sıfır üçüncü parti paket, yalnızca HTTPS + TLS 1.2+ bağlantılar, yerel açık port yok, telemetri yok.
- **Uygulama İçi Güncelleme:** GitHub Releases üzerinden yeni sürümleri otomatik kontrol eder, **SHA-256** ile doğrular ve kullanıcı onayıyla ayarlarınızı (`%APPDATA%\FinanceTracker\`) koruyarak günceller.

---

## Kurulum ve Kullanım

### Son Kullanıcılar İçin (Önerilen)
1. [Releases](../../releases/latest) sayfasından en son `FinanceTracker_Setup_vX.Y.Z.exe` dosyasını indirin.
2. Kurulumu tamamlayıp **FinanceTracker**'ı başlatın.
3. İsterseniz **Ayarlar → Sistem & Ekran** altından *Windows açıldığında otomatik başlat* seçeneğini açın.

### Kaynak Koddan Çalıştırma
Harici bir paket kurulumu gerektirmez (Python 3.11+ standart kütüphanesi yeterlidir):
```powershell
pyw FinanceTracker.pyw
```
veya `baslat.bat` dosyasına çift tıklayın.

---

## Klavye Kısayolları ve Kontroller

| Eylem | Kontrol |
|---|---|
| Göster / Gizle | `Ctrl + Alt + K` *(Ayarlar'dan değiştirilebilir)* veya Sistem Tepsisi tıkı |
| Taşıma | Üst başlıktan veya boş alandan sürükle *(Sabitleme kapalıyken)* |
| Boyutlandırma | Sağ / alt kenar veya sağ alt köşeden sürükle |
| Sabitle & Kilitle | Üst çubuktaki **Raptiye** ikonu |
| Hızlı Menü | Pencere üzerinde sağ tık |
| Dikey Kaydırma | Pencere daraltıldığında fare tekerleği (scroll) |

---

## Proje Yapısı

```text
FinanceTracker/
├── main.py                  # Ana giriş noktası
├── FinanceTracker.pyw       # Konsolsuz Windows başlatıcı
├── baslat.bat               # Tek tık başlatma betiği
├── config/
│   └── version.py           # Merkezi sürüm ve GitHub depo bilgileri
├── finance_tracker/         # Ana uygulama, piyasa veri sağlayıcısı ve arayüz
├── updater/                 # GitHub Releases kontrol, SHA-256 doğrulama, indirme ve kurulum
├── ui/                      # Güncelleme bildirim ve indirme ilerleme pencereleri
├── packaging/               # PyInstaller & Inno Setup kurulum betikleri
└── tests/                   # Birim, güvenlik, bellek ve güncelleyici testleri
```

---

## Test ve Sürüm Paketleme

Tüm otomatik testleri çalıştırmak için:
```powershell
py -m unittest discover -s tests -v
```

Yeni bir Windows kurulum paketi + `.sha256` üretmek için (`config/version.py` içindeki sürümü ve `GITHUB_OWNER` bilgisini güncelledikten sonra):
```powershell
powershell -ExecutionPolicy Bypass -File packaging\build_release.ps1
```

Çıktılar `dist\installer\` altında oluşur:
- `FinanceTracker_Setup_vX.Y.Z.exe`
- `FinanceTracker_Setup_vX.Y.Z.exe.sha256`

Bu iki dosyayı GitHub **Releases** bölümüne `vX.Y.Z` etiketiyle yüklemeniz yeterlidir.

---

## Lisans

Bu proje [MIT Lisansı](LICENSE) ile lisanslanmıştır.
