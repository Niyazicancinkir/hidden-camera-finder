# Cihaz dedektifi

Yalnızca sahibi olduğunuz veya açık izin aldığınız ağlarda ve ortamlarda kullanın.

## Kurulum ve çalıştırma

Windows ve Python 3.11 için proje klasöründe:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m streamlit run src\app_dashboard.py
```

Panel `python src\app_dashboard.py` ile de başlatılabilir. Optik mod, tarayıcının değil Streamlit sunucusunun bağlı olduğu kamerayı kullanır. DroidCam istemcisini açıp telefonu bağladıktan sonra panelde kamera aygıtını adına göre seçin; Windows'ta DirectShow ve Media Foundation aygıtları listelenir. Liste boşsa **Kamera listesini yenile** düğmesini kullanın. Yeşil tek renk görüntü gelirse DroidCam telefon uygulamasında yayını başlatın, kamera iznini verin ve Windows istemcisinde canlı önizlemeyi doğrulayın; başka kamera uygulamalarını kapatıp panelde durdur/başlat yapın.

## Modülleri ayrı çalıştırma

```powershell
python src\v1_network_scanner.py
python src\v2_rf_rssi_radar.py
python src\v2_rf_rssi_radar.py --ble-only
python src\v3_optical_magnetometer.py --mode optical --camera 0
python src\v3_optical_magnetometer.py --mode ir --camera 0
python src\v3_optical_magnetometer.py --mode sensor --port 5005
```

Optik penceresini `q` ile kapatın. Wi-Fi taraması Windows, etkin bir Wi-Fi adaptörü ve WLAN hizmeti gerektirir. BLE için Bluetooth adaptörü ve işletim sistemi izinleri gerekir.

## Manyetometre bağlantısı

Panelde sensörü başlatın. Telefonu bilgisayarla aynı güvenilir ağa bağlayın. Sensor Logger uygulamasında manyetometreyi etkinleştirip HTTP Push URL'sine paneldeki `http://BILGISAYAR_IP:5005/data` adresini girin ve kaydı başlatın. Sensor Logger HTTP Push kullanır; doğrudan UDP göndermez. Windows güvenlik duvarı gelen bağlantıyı engelliyorsa yalnızca güvenilir ağ için izin verin.

UDP ile gönderen bir uygulama `5005` portuna `{"x": 12, "y": 23, "z": 34}` veya `{"magnetometer": {"x": 12, "y": 23, "z": 34}}` biçiminde, µT cinsinden JSON gönderebilir. Dinleyici HTTP ve UDP üzerinden kimlik doğrulaması yapmaz; işlem bitince panelden durdurun.

Ortamı kalibre etmek için sensör verisi geldikten sonra **Ortamı kalibre et** düğmesine basın. Referans son en fazla 20 örneğin bileşke ortalamasıdır.

## Sınırlar

- Yerel ağ taraması varsayılan rota IP'sinin `/24` ağını varsayar; bu gerçek alt ağ maskesi olmayabilir. Ping, ARP, istemci izolasyonu ve güvenlik duvarları cihazları gizleyebilir. OUI kaynağı `manuf` paketindeki Wireshark üretici verisidir; veri güncelliği paket sürümüne bağlıdır. Yerel/rastgele MAC'lerde üretici güvenilir değildir. TP-Link bir OUI eşleşmesi olarak tanınır, Tapo modeli olarak doğrulanamaz.
- Panelde çevrimiçi üretici sorgusu varsayılan olarak açıktır ve yalnızca risk puanı sıfırdan büyük cihazların benzersiz OUI öneklerini (MAC'in ilk 3 baytı) MACLookup API'ye gönderir; tam MAC ve IP gönderilmez. İnternet/API yoksa yerel sonuç korunur. İstenirse taramadan önce kutu kapatılabilir. Harici üretici bilgisi de cihaz modelini veya kamera olduğunu doğrulamaz.
- Paneldeki güvenli port testi yalnızca taramada açık bulunan portta TCP bağlantısını dener; HTTP portlarında `HEAD /` başlık isteği yapar, RTSP/video akışını istemez ve kimlik bilgisi göndermez.
- Netsh Wi-Fi sinyal yüzdesi `dBm ≈ yüzde / 2 − 100` ile yaklaşık çevrilir; BLE ve Wi-Fi eşikleri mesafe ölçmez. Delta için önce referans alıp ardından yeniden tarayın. Yeni veya kaybolan cihazların referans farkı hesaplanamaz.
- Sinyalle yaklaşma modu son taramada bulunan bir Wi-Fi erişim noktasını veya BLE yayıncısını yaklaşık 3 saniyede bir ölçer; tarayıcıda **Sesi başlat** ile yerel bip sesi açılır ve sinyal güçlendikçe bip aralığı kısalır. Wi-Fi istemci cihazlarının RSSI değeri bu yöntemle alınamaz; dBm mesafe ölçümü değildir, ortam ve anten yönü sonucu etkiler.
- Optik/manyetik sekmesinde **Uyarı sesini aç** düğmesi tarayıcıda yerel sesi etkinleştirir. Kararlı lens parlaması adayı oluşunca tek bip, kalibre edilmiş manyetometre sapması alarm eşiğini geçince tekrarlayan bip duyulur; sapma büyüdükçe aralık kısalır. Ses kaydedilmez veya ağa gönderilmez; manyetik/optik alarm tek başına kamera kanıtı değildir.
- Optik ve mor renk filtresi kamera ya da IR ışınımı teşhis etmez. Gerçek IR duyarlılığı, kamera filtresine ve donanımına bağlıdır. Dairesel ve kararlı yansımalar da vida veya metal olabilir.
- Manyetik sapma kamera kanıtı değildir. Tüm yöntemler yanlış pozitif ve yanlış negatif üretebilir; sonuç alınmaması güvenli ortam garantisi vermez.
