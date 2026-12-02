# HızlıIndir

Python + PyQt6 ile yazılmış, ücretsiz ve açık kaynaklı, çoklu bağlantılı bir indirme yöneticisi (Windows).


## İndir

En son sürümü **[Releases](../../releases/latest)** sayfasından indirin:

- `HizliIndir-Windows.zip`: Uygulama. Zip'i bir klasöre çıkarın ve `HizliIndir.exe` dosyasını çalıştırın. Python kurmanız gerekmez.
- `HizliIndir-Eklenti.zip`: Chrome/Edge eklentisi. Zip'i bir klasöre çıkarın ve aşağıdaki "Tarayıcı eklentisi" adımlarıyla yükleyin.

Uygulama dijital olarak imzalı olmadığı için Windows ilk açılışta "Windows kişisel bilgisayarınızı korudu" uyarısı gösterebilir. **Ek bilgi → Yine de çalıştır** ile açabilirsiniz.

## Özellikler

- **Çoklu bağlantılı indirme:** Dosya 1–32 parçaya bölünür ve parçalar aynı anda indirilir. Bir bağlantı işini bitirince en büyük kalan parça ikiye bölünür, boşta kalan bağlantı ikinci yarıyı devralır (dinamik bölümleme).
- **Duraklat / devam ettir:** Sunucu destekliyorsa indirme, uygulama kapansa bile kaldığı yerden devam eder.
- **Kuyruk:** Aynı anda kaç dosya indirileceğini siz belirlersiniz. Sağ tık menüsünden sıra değiştirilebilir.
- **Zamanlayıcı:** Kuyruğu seçtiğiniz gün ve saatte başlatır ya da durdurur. İsterseniz kuyruk bitince bilgisayarı kapatır.
- **Kategoriler:** Dosyalar türüne göre (Videolar, Müzik, Belgeler, Programlar…) ayrı klasörlere kaydedilir. Kategoriler Ayarlar'dan düzenlenebilir.
- **Video indirme:** Videoların üzerinde **"Bu videoyu indir"** butonu çıkar. Tıklayınca kalite seçebilir (1080p, 720p, … ya da sadece ses / MP3) ve indirebilirsiniz. YouTube, Vimeo, X, Instagram, TikTok, Facebook, Twitch, Dailymotion, SoundCloud ve [yt-dlp'nin desteklediği](https://github.com/yt-dlp/yt-dlp/blob/master/supportedsites.md) diğer siteler desteklenir. Diğer sitelerde sayfada oynayan HLS (.m3u8), DASH (.mpd) ve MP4 akışları yakalanır ve tek dosyada birleştirilir.
- **Tarayıcı eklentisi:** Chrome ve Edge'deki indirmeleri yakalar. Sağ tık menüsüne "HızlıIndir ile indir" ve "Bu sayfadaki videoyu indir" seçeneklerini ekler. Eklenti simgesinde o sayfada yakalanan medya sayısı görünür.
- **Pano takibi:** İsteğe bağlı olarak panoya kopyalanan indirme bağlantılarını yakalar.
- **Sistem tepsisi:** Kapatınca arka planda çalışmaya devam eder.

## Kaynak koddan çalıştırma

1. [Python 3.10 veya üstünü](https://www.python.org/downloads/) kurun. Kurulumda **"Add python.exe to PATH"** kutusunu işaretleyin.
2. `Kur.bat` dosyasına çift tıklayın.
3. `Baslat.bat` ile uygulamayı açın.

Tek dosyalık bir `.exe` isterseniz `ExeYap.bat` dosyasını çalıştırın. Çıktı `dist\HizliIndir\HizliIndir.exe` konumuna yazılır.

## Tarayıcı eklentisi (Chrome / Edge)

1. Adres çubuğuna `chrome://extensions` (Edge'de `edge://extensions`) yazın.
2. Sağ üstteki **Geliştirici modu** anahtarını açın.
3. **Paketlenmemiş öğe yükle** düğmesine basıp `extension` klasörünü seçin (Releases sayfasındaki `HizliIndir-Eklenti.zip` ya da kaynak koddan çalıştırıyorsanız `Kur.bat` sonrası bu klasördeki `extension`).
   Eklentiyi daha önce yüklediyseniz, eklenti kartındaki **yenile (↻)** düğmesine basmanız yeterli.

Uygulama açıkken, listedeki uzantılara sahip indirmeler otomatik olarak HızlıIndir'e aktarılır. Uygulama kapalıysa indirmeyi tarayıcı yapar. Eklenti simgesine tıklayarak yakalamayı kapatabilir, uzantı listesini değiştirebilir ya da tüm dosya türlerini yakalayabilirsiniz.

Eklenti, uygulamayla yalnızca `127.0.0.1:9614` adresi üzerinden konuşur. Oturum açılması gereken sitelerden indirme yapabilmek için ilgili sitenin çerezleri de uygulamaya iletilir.

## Hız

- Varsayılan olarak her dosya **16 bağlantıyla** indirilir. **Ayarlar → Genel → Varsayılan bağlantı sayısı** ile 32'ye kadar çıkarabilirsiniz. Her indirmede **Dosya İndirme Bilgisi** penceresinden ayrıca seçebilirsiniz.
- YouTube gibi sitelerde görüntü ve ses aynı anda, çok bağlantılı olarak indirilir ve sonra birleştirilir. İstekler 8 MB'lık parçalara bölünür; böylece sitenin uzun bağlantılara uyguladığı hız sınırına takılmaz.
- HLS/DASH gibi parçalı akışlarda 16'ya kadar parça aynı anda indirilir.
- Veri akışı duran bağlantılar birkaç saniye içinde kesilip yeniden açılır. Süresi dolan video adresleri, indirilen kısım korunarak yenilenir.
- Sorun yaşarsanız **Yardım → Kayıt dosyasını aç** ile ne olduğunu görebilirsiniz.
- Ulaşılabilecek en yüksek hız internet bağlantınızın ve karşı sunucunun hızıyla sınırlıdır.

## Video indirme

1. Uygulama açıkken bir video sayfasına girin ve videoyu oynatın.
2. Videonun sağ üst köşesinde çıkan **Bu videoyu indir** butonuna tıklayın. Buton çıkmazsa eklenti simgesine tıklayıp **Bu sayfadaki videoyu indir** deyin.
3. Açılan pencerede kaliteyi seçip **Şimdi İndir**'e basın.

Bağlantıyı elle de ekleyebilirsiniz: araç çubuğundaki **Video İndir** düğmesine basıp adresi yapıştırın.

Video siteleri sık sık değişiklik yapar. İndirme bir gün çalışmazsa **Yardım → Video bileşenlerini güncelle** menüsünü kullanın ya da `Kur.bat` dosyasını yeniden çalıştırın.

Not: YouTube'un kullanım koşulları, kendi uygulaması dışında video indirmeye izin vermez. Bu özelliği kendi videolarınız ya da indirme izni olan içerikler için kullanın.

## Veriler

Ayarlar ve indirme listesi `%APPDATA%\HizliIndir` klasöründe tutulur. Varsayılan indirme klasörü `İndirilenler\HizliIndir` klasörüdür.

## Lisans

[MIT](LICENSE) © 2026 Yunus Özkul

Bu program; [yt-dlp](https://github.com/yt-dlp/yt-dlp), [FFmpeg](https://ffmpeg.org), [PyQt6](https://www.riverbankcomputing.com/software/pyqt/) ve [Deno](https://deno.com) kullanır. Bu bileşenler kendi lisanslarına tabidir. Videoları indirirken ilgili sitenin kullanım koşullarına ve telif haklarına uymak kullanıcının sorumluluğundadır.

## Proje yapısı

```
hizliindir/
  engine.py       indirme motoru (parçalama, devam ettirme, hız ölçümü)
  manager.py      liste, kuyruk, zamanlayıcı, kategoriler, ayarlar
  media.py        video/ses indirme (yt-dlp, ffmpeg ile birleştirme)
  bridge.py       tarayıcı eklentisi için yerel HTTP köprüsü
tools/make_icons.py  simgeleri üretir (Kur.bat bunu kendisi çalıştırır)
  main_window.py  ana pencere ve sistem tepsisi
  dialogs.py      yeni indirme, ilerleme, zamanlayıcı ve ayar pencereleri
extension/        Chrome/Edge eklentisi (Manifest V3)
```
