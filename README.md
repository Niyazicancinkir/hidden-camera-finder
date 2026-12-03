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

Panel `python src\app_dashboard.py` ile de başlatılabilir. Optik mod, tarayıcının değil Streamlit sunucusunun bağlı olduğu kamerayı kullanır. Telefonu kamera olarak kullanmak için bilgisayarda kamera aygıtı olarak tanıtın.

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
- Netsh Wi-Fi sinyal yüzdesi `dBm ≈ yüzde / 2 − 100` ile yaklaşık çevrilir; BLE ve Wi-Fi eşikleri mesafe ölçmez. Delta için önce referans alıp ardından yeniden tarayın. Yeni veya kaybolan cihazların referans farkı hesaplanamaz.
- Optik ve mor renk filtresi kamera ya da IR ışınımı teşhis etmez. Gerçek IR duyarlılığı, kamera filtresine ve donanımına bağlıdır. Dairesel ve kararlı yansımalar da vida veya metal olabilir.
- Manyetik sapma kamera kanıtı değildir. Tüm yöntemler yanlış pozitif ve yanlış negatif üretebilir; sonuç alınmaması güvenli ortam garantisi vermez.
