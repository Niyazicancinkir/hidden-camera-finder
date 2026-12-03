import asyncio
import subprocess
import sys
import time

import cv2
import streamlit as st
from bleak.exc import BleakError

from v1_network_scanner import local_network, scan_network
from v2_rf_rssi_radar import add_delta, scan_ble, scan_wifi
from v3_optical_magnetometer import GlintDetector, MagnetometerListener, highlight_ir


if __name__ == "__main__" and not st.runtime.exists():
    raise SystemExit(subprocess.call([sys.executable, "-m", "streamlit", "run", __file__]))


st.set_page_config(page_title="Cihaz dedektifi", page_icon=":material/radar:", layout="wide")
st.title("Cihaz dedektifi")
st.caption("Üç aşama · Ağ / Radyo / Optik ve manyetik")
st.warning("Yalnızca izinli ortamlarda kullanın. Sonuçlar cihazın kamera olduğunu veya ortamın güvenli olduğunu kanıtlamaz.")

for key, value in {
    "network_results": None,
    "rf_results": [],
    "rf_baseline": {},
    "rf_has_baseline": False,
    "camera": None,
    "detector": None,
    "listener": None,
}.items():
    if key not in st.session_state:
        st.session_state[key] = value

network_tab, radio_tab, optical_tab = st.tabs(
    ["01 · Yerel ağ", "02 · Sinyal radarı", "03 · Optik + manyetik"], key="active_tab", on_change="rerun"
)

if network_tab.open:
    with network_tab:
        st.header("Yerel ağ dedektifi")
        st.caption("Yerel IP üzerinden varsayılan /24 taranır; gerçek alt ağ maskesi farklı olabilir.")
        permitted = st.checkbox("Bu ağda tarama yapma yetkim var")
        if st.button("Ağı tara", disabled=not permitted):
            try:
                with st.spinner("Ping, ARP ve port taraması yapılıyor..."):
                    st.session_state.network_results = scan_network()
            except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
                st.error(f"Ağ taraması başarısız: {exc}")
        if st.session_state.network_results is not None:
            address, subnet, devices = st.session_state.network_results
            with st.container(horizontal=True):
                st.metric("Yerel IP", address, border=True)
                st.metric("Taranan ağ", subnet, border=True)
                st.metric("ARP cihazları", len(devices), border=True)
            if devices:
                st.dataframe(devices, hide_index=True)
            else:
                st.info("ARP tablosunda eşleşen cihaz bulunamadı.")
        st.caption("Üretici bilgisi OUI veritabanına dayanır; rastgele MAC, AP izolasyonu, ICMP engeli ve güvenlik duvarları sonuçları etkiler. Açık port kamera kanıtı değildir.")

if radio_tab.open:
    with radio_tab:
        st.header("Sinyal radarı")
        st.caption("Ağlara bağlanmadan çevrede görülen Wi-Fi ve BLE yayınlarını tarar.")
        wifi = st.checkbox("Wi-Fi", value=True)
        ble = st.checkbox("Bluetooth Low Energy", value=True)
        only_changes = st.checkbox("Yalnızca referansa göre değişenleri göster")
        delta_min = st.slider("En az mutlak değişim (dB)", 1, 30, 5)
        if st.button("Sinyalleri tara", disabled=not (wifi or ble)):
            found = []
            with st.spinner("Sinyaller taranıyor..."):
                if wifi:
                    try:
                        found.extend(scan_wifi())
                    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
                        st.error(f"Wi-Fi taraması başarısız: {exc}")
                if ble:
                    try:
                        found.extend(asyncio.run(scan_ble()))
                    except (OSError, RuntimeError, BleakError) as exc:
                        st.error(f"BLE taraması başarısız: {exc}")
            st.session_state.rf_results = found
        if st.button("Mevcut taramayı referans al", disabled=not st.session_state.rf_results):
            st.session_state.rf_baseline = {
                (item["Tür"], item["Adres"]): item["RSSI (dBm)"] for item in st.session_state.rf_results
            }
            st.session_state.rf_has_baseline = True
        rows = add_delta(st.session_state.rf_results, st.session_state.rf_baseline)
        if only_changes:
            rows = [item for item in rows if item["Delta (dB)"] is not None and abs(item["Delta (dB)"]) >= delta_min]
        if rows:
            st.dataframe(rows, hide_index=True)
        elif only_changes and not st.session_state.rf_has_baseline:
            st.info("Önce tarama yapıp referans alın; ardından yeniden tarayın.")
        else:
            st.info("Görüntülenecek sinyal yok.")
        st.caption("Wi-Fi dBm değerleri netsh yüzdesinden yaklaşık hesaplanır. Sıcaklık bir mesafe ölçümü değildir; duvarlar, antenler ve yayın gücü sonucu değiştirir. Gizli SSID, görünmeyen veya yayın yapmayan cihazı garantiyle ortaya çıkarmaz.")


@st.fragment(run_every=0.25 if st.session_state.camera is not None else None)
def camera_view():
    capture = st.session_state.camera
    if capture is None:
        return
    ok, frame = capture.read()
    if not ok:
        capture.release()
        st.session_state.camera = None
        st.error("Kameradan kare okunamadı; kamera kapatıldı.")
        return
    if st.session_state.optical_mode == "Lens parlaması":
        image, count = st.session_state.detector.process(
            frame, st.session_state.brightness, st.session_state.min_area, st.session_state.max_area,
            st.session_state.circularity, st.session_state.consistency
        )
        st.metric("Tutarlı parlama adayı", count)
    else:
        image, count = highlight_ir(frame, st.session_state.ir_brightness)
        st.metric("İşaretli piksel", count)
    st.image(cv2.cvtColor(image, cv2.COLOR_BGR2RGB), channels="RGB")


@st.fragment(run_every=0.5 if st.session_state.listener is not None else None)
def sensor_view():
    listener = st.session_state.listener
    if listener is None:
        return
    samples, baseline, error = listener.snapshot()
    if error:
        st.warning(error)
    if not samples:
        st.info("Manyetometre verisi bekleniyor.")
        return
    timestamp, xyz, magnitude = samples[-1]
    with st.container(horizontal=True):
        st.metric("Alan şiddeti", f"{magnitude:.1f} µT", border=True)
        st.metric("Referans", f"{baseline:.1f} µT" if baseline is not None else "Kalibre edilmedi", border=True)
        st.metric("Sapma", f"{abs(magnitude - baseline):.1f} µT" if baseline is not None else "—", border=True)
    st.caption(f"x: {xyz[0]:.1f} · y: {xyz[1]:.1f} · z: {xyz[2]:.1f} µT | Son veri: {time.time() - timestamp:.1f} sn önce")
    if time.time() - timestamp > 5:
        st.warning("Sensör verisi güncel değil.")
    elif baseline is not None and abs(magnitude - baseline) >= st.session_state.mag_threshold:
        st.error("Manyetik alan sapması algılandı.")
    if st.button("Ortamı kalibre et"):
        try:
            listener.calibrate()
        except ValueError as exc:
            st.error(str(exc))
        st.rerun(scope="fragment")
    st.line_chart({"Alan (µT)": [sample[2] for sample in samples]})


if optical_tab.open:
    with optical_tab:
        st.header("Optik ve manyetik tarama")
        st.caption("Kamera, Streamlit sunucusunun bağlı olduğu bilgisayarda açılır.")
        left, right = st.columns(2)
        with left:
            st.subheader("Optik tarama")
            st.selectbox("Mod", ["Lens parlaması", "Mor / IR vurgusu"], key="optical_mode")
            camera_index = st.number_input("Kamera numarası", 0, 10, 0, disabled=st.session_state.camera is not None)
            if st.session_state.optical_mode == "Lens parlaması":
                st.slider("Parlaklık eşiği", 245, 254, 245, key="brightness")
                st.slider("En küçük alan (piksel²)", 1, 100, 3, key="min_area")
                st.slider("En büyük alan (piksel²)", 101, 2000, 300, key="max_area")
                st.slider("En az dairesellik", 0.70, 0.98, 0.70, 0.01, key="circularity")
                st.slider("Ardışık kare sayısı", 2, 15, 3, key="consistency")
            else:
                st.slider("Mor alan parlaklığı", 20, 255, 100, key="ir_brightness")
            if st.session_state.camera is None:
                if st.button("Kamerayı başlat"):
                    capture = cv2.VideoCapture(int(camera_index))
                    if not capture.isOpened():
                        capture.release()
                        st.error("Kamera açılamadı. Kamera numarasını ve işletim sistemi izinlerini kontrol edin.")
                    else:
                        st.session_state.camera = capture
                        st.session_state.detector = GlintDetector()
                        st.rerun()
            elif st.button("Kamerayı durdur"):
                st.session_state.camera.release()
                st.session_state.camera = None
                st.rerun()
            camera_view()
            st.caption("Parlama filtresi yansımaları azaltır ama vida, cam ve metal yanlış alarm verebilir. IR modu yalnızca kameranın görünür kaydettiği mor tonları vurgular; gerçek IR algılama donanıma bağlıdır.")
        with right:
            st.subheader("Manyetometre")
            st.slider("Sapma alarmı (µT)", 1.0, 100.0, 10.0, 1.0, key="mag_threshold")
            if st.session_state.listener is None:
                if st.button("Sensörü dinle"):
                    try:
                        listener = MagnetometerListener()
                        listener.start()
                        st.session_state.listener = listener
                        st.rerun()
                    except OSError as exc:
                        st.error(f"5005 portu açılamadı: {exc}")
            elif st.button("Sensörü durdur"):
                st.session_state.listener.stop()
                st.session_state.listener = None
                st.rerun()
            try:
                address, _ = local_network()
                st.code(f"http://{address}:5005/data")
            except (OSError, RuntimeError):
                st.caption("Yerel IP bulunamadı; HTTP Push URL'sinde bilgisayarınızın yerel IP adresini kullanın.")
            st.caption("Sensor Logger: HTTP Push URL'sini ayarlayıp manyetometre kaydını başlatın. Alternatif: UDP 5005 ile JSON gönderin. Dinleyici ağdaki cihazlara açıktır; yalnızca güvenilir ağda kullanın.")
            sensor_view()
            st.caption("Alan sapması metal, mıknatıs ve diğer elektroniklerden kaynaklanabilir; kamera kanıtı değildir.")

