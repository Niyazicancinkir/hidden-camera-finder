import asyncio
import subprocess
import sys
import time

import cv2
import streamlit as st
from bleak.exc import BleakError
from cv2_enumerate_cameras import enumerate_cameras

from v1_network_scanner import local_network, probe_open_port, scan_network
from v2_rf_rssi_radar import add_delta, beep_period_seconds, find_target_rssi, scan_ble, scan_wifi
from v3_optical_magnetometer import GlintDetector, MagnetometerListener, highlight_ir, magnetic_beep_period


if __name__ == "__main__" and not st.runtime.exists():
    raise SystemExit(subprocess.call([sys.executable, "-m", "streamlit", "run", __file__]))


st.set_page_config(page_title="Cihaz dedektifi", page_icon=":material/radar:", layout="wide")

_APPROACH_BEEPER = st.components.v2.component(
        "approach_rssi_beeper",
        html="""
<div id="beeper-root">
    <button id="beeper-start" type="button">Sesi başlat</button>
    <button id="beeper-stop" type="button" disabled>Sesi durdur</button>
    <span id="beeper-status" role="status">Ses kapalı</span>
</div>
""",
        css="""
#beeper-root { display: flex; align-items: center; gap: 0.6rem; color: var(--st-text-color); font-family: var(--st-font); }
button { border: 1px solid var(--st-border-color); border-radius: var(--st-base-radius); padding: 0.45rem 0.8rem; color: var(--st-text-color); background: var(--st-secondary-background-color); cursor: pointer; }
button:disabled { opacity: 0.5; cursor: not-allowed; }
""",
        js="""
const instances = new WeakMap()

export default function (component) {
    const { data, parentElement } = component
    let state = instances.get(parentElement)
    if (!state) {
        const root = parentElement.querySelector("#beeper-root")
        state = {
            start: root.querySelector("#beeper-start"),
            stop: root.querySelector("#beeper-stop"),
            status: root.querySelector("#beeper-status"),
            context: null,
            timer: null,
            playing: false,
            period: 1.6,
            rssi: null,
        }
        const pulse = () => {
            if (!state.playing || !state.context) return
            const now = state.context.currentTime
            const oscillator = state.context.createOscillator()
            const gain = state.context.createGain()
            oscillator.type = "sine"
            oscillator.frequency.value = 880
            gain.gain.setValueAtTime(0.0001, now)
            gain.gain.exponentialRampToValueAtTime(0.12, now + 0.015)
            gain.gain.exponentialRampToValueAtTime(0.0001, now + 0.12)
            oscillator.connect(gain)
            gain.connect(state.context.destination)
            oscillator.start(now)
            oscillator.stop(now + 0.13)
            state.timer = window.setTimeout(pulse, state.period * 1000)
        }
        state.start.onclick = async () => {
            const AudioContext = window.AudioContext || window.webkitAudioContext
            if (!AudioContext) {
                state.status.textContent = "Bu tarayıcı ses üretimini desteklemiyor"
                return
            }
            state.context = state.context || new AudioContext()
            await state.context.resume()
            state.playing = true
            state.status.textContent = "Ses açık · sinyal güçlendikçe hızlanır"
            pulse()
            state.start.disabled = true
            state.stop.disabled = false
        }
        state.stop.onclick = () => {
            state.playing = false
            window.clearTimeout(state.timer)
            state.timer = null
            state.status.textContent = "Ses kapalı"
            state.start.disabled = state.rssi === null
            state.stop.disabled = true
        }
        instances.set(parentElement, state)
    }

    state.rssi = Number.isFinite(data?.rssi) ? data.rssi : null
    state.period = Number.isFinite(data?.period) ? data.period : 1.6
    if (state.rssi === null && state.playing) {
        state.playing = false
        window.clearTimeout(state.timer)
        state.timer = null
    }
    state.start.disabled = state.rssi === null || state.playing
    state.stop.disabled = !state.playing
    if (state.rssi === null) {
        state.status.textContent = "Hedef sinyal bekleniyor"
    } else if (!state.playing) {
        state.status.textContent = `Ses kapalı · yaklaşık ${state.period.toFixed(2)} sn aralık`
    }
    return () => {
        if (state.timer) window.clearTimeout(state.timer)
        if (state.context) state.context.close()
        instances.delete(parentElement)
    }
}
""",
)

_ALERT_BEEPER = st.components.v2.component(
        "optical_magnetic_alert_beeper",
        html="""
<div id="alert-beeper-root">
    <button id="alert-sound-on" type="button">Uyarı sesini aç</button>
    <button id="alert-sound-off" type="button" disabled>Sesi kapat</button>
    <span id="alert-sound-status" role="status">Ses kapalı</span>
</div>
""",
        css="""
#alert-beeper-root { display: flex; align-items: center; gap: 0.6rem; color: var(--st-text-color); font-family: var(--st-font); }
button { border: 1px solid var(--st-border-color); border-radius: var(--st-base-radius); padding: 0.4rem 0.7rem; color: var(--st-text-color); background: var(--st-secondary-background-color); cursor: pointer; }
button:disabled { opacity: 0.5; cursor: not-allowed; }
""",
        js="""
const instances = new WeakMap()

export default function (component) {
    const { data, parentElement } = component
    let state = instances.get(parentElement)
    if (!state) {
        const root = parentElement.querySelector("#alert-beeper-root")
        state = {
            start: root.querySelector("#alert-sound-on"),
            stop: root.querySelector("#alert-sound-off"),
            status: root.querySelector("#alert-sound-status"),
            context: null,
            timer: null,
            enabled: false,
            active: false,
            mode: "once",
            period: 0.8,
            frequency: 880,
            label: "",
        }
        const clearTimer = () => {
            if (state.timer !== null) window.clearTimeout(state.timer)
            state.timer = null
        }
        const beep = () => {
            if (!state.enabled || !state.active || !state.context) return
            const now = state.context.currentTime
            const oscillator = state.context.createOscillator()
            const gain = state.context.createGain()
            oscillator.type = "sine"
            oscillator.frequency.value = state.frequency
            gain.gain.setValueAtTime(0.0001, now)
            gain.gain.exponentialRampToValueAtTime(0.10, now + 0.012)
            gain.gain.exponentialRampToValueAtTime(0.0001, now + 0.11)
            oscillator.connect(gain)
            gain.connect(state.context.destination)
            oscillator.start(now)
            oscillator.stop(now + 0.12)
            if (state.mode === "repeat" && state.enabled && state.active) {
                state.timer = window.setTimeout(beep, state.period * 1000)
            }
        }
        state.start.onclick = async () => {
            const AudioContext = window.AudioContext || window.webkitAudioContext
            if (!AudioContext) {
                state.status.textContent = "Tarayıcı ses üretimini desteklemiyor"
                return
            }
            state.context = state.context || new AudioContext()
            await state.context.resume()
            state.enabled = true
            state.start.disabled = true
            state.stop.disabled = false
            state.status.textContent = state.active ? `${state.label} · ses açık` : "Ses açık · algılama bekleniyor"
            if (state.active) beep()
        }
        state.stop.onclick = () => {
            state.enabled = false
            clearTimer()
            state.start.disabled = false
            state.stop.disabled = true
            state.status.textContent = "Ses kapalı"
        }
        state.clearTimer = clearTimer
        state.beep = beep
        instances.set(parentElement, state)
    }

    const wasActive = state.active
    state.active = Boolean(data?.active)
    state.mode = data?.mode === "repeat" ? "repeat" : "once"
    state.period = Number.isFinite(data?.period) ? data.period : 0.8
    state.frequency = Number.isFinite(data?.frequency) ? data.frequency : 880
    state.label = data?.label ?? "Uyarı"
    if (state.active && !wasActive && state.enabled) state.beep()
    if (!state.active) state.clearTimer()
    state.start.disabled = state.enabled
    state.stop.disabled = !state.enabled
    if (state.enabled) {
        state.status.textContent = state.active
            ? `${state.label} · ses açık${state.mode === "repeat" ? ` · ${state.period.toFixed(2)} sn aralık` : ""}`
            : "Ses açık · algılama bekleniyor"
    }
    return () => {
        state.clearTimer()
        if (state.context) state.context.close()
        instances.delete(parentElement)
    }
}
""",
)

st.title("Cihaz dedektifi")
st.caption("Üç aşama · Ağ / Radyo / Optik ve manyetik")
st.warning("Yalnızca izinli ortamlarda kullanın. Sonuçlar cihazın kamera olduğunu veya ortamın güvenli olduğunu kanıtlamaz.")

for key, value in {
    "network_results": None,
    "rf_results": [],
    "rf_baseline": {},
    "rf_has_baseline": False,
    "camera": None,
    "camera_backend": None,
    "detector": None,
    "listener": None,
    "rf_permitted": False,
    "approach_tracking": False,
    "approach_target": None,
    "approach_rssi": None,
}.items():
    if key not in st.session_state:
        st.session_state[key] = value

network_tab, radio_tab, optical_tab = st.tabs(
    ["01 · Yerel ağ", "02 · Sinyal radarı", "03 · Optik + manyetik"], key="active_tab", on_change="rerun"
)


@st.fragment(run_every=3 if st.session_state.approach_tracking else None)
def approach_tracking_view():
    target = st.session_state.approach_target
    if not st.session_state.approach_tracking or not target:
        return

    kind, address, name = target
    try:
        with st.spinner("Hedef sinyal ölçülüyor..."):
            records = scan_wifi() if kind == "Wi-Fi" else asyncio.run(scan_ble(seconds=2.2))
        rssi = find_target_rssi(records, kind, address)
        st.session_state.approach_rssi = rssi
    except (OSError, RuntimeError, subprocess.SubprocessError, BleakError) as exc:
        rssi = None
        st.session_state.approach_rssi = None
        st.warning(f"Sinyal ölçümü başarısız: {exc}")

    if rssi is None:
        st.warning("Hedef bu ölçümde görünmedi. Tarama sürüyor; cihaz reklam yapmıyor veya sinyal anlık kaybolmuş olabilir.")
    else:
        period = beep_period_seconds(rssi)
        st.metric("Seçili hedef", name, help=address)
        st.metric("Canlı sinyal", f"{rssi} dBm", "Daha az negatif = daha güçlü")
        st.progress(max(0.0, min(1.0, (rssi + 100) / 70)), text="Göreli sinyal seviyesi · mesafe ölçümü değildir")
        st.caption(f"Ses aralığı: yaklaşık {period:.2f} sn · sinyal güçlendikçe aralık kısalır.")

    _APPROACH_BEEPER(
        key="approach_rssi_beeper",
        data={"rssi": rssi, "period": beep_period_seconds(rssi) if rssi is not None else None},
    )


if network_tab.open:
    with network_tab:
        st.header("Yerel ağ dedektifi")
        st.caption("Yerel IP üzerinden varsayılan /24 taranır; gerçek alt ağ maskesi farklı olabilir.")
        permitted = st.checkbox("Bu ağda tarama yapma yetkim var")
        online_lookup = st.checkbox(
            "Risk puanı olan cihazların üreticisini MACLookup ile sorgula",
            value=True,
            help="Sorguda yalnızca MAC adresinin ilk 3 baytı (OUI) gönderilir; tam MAC ve IP gönderilmez. İnternet bağlantısı gerekir.",
        )
        if st.button("Ağı tara", disabled=not permitted):
            try:
                with st.spinner("Ping, ARP ve port taraması yapılıyor..."):
                    st.session_state.network_results = scan_network(enrich_vendors=online_lookup)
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
                probe_candidates = {
                    f"{item['IP']} — {item['Açık portlar']}": item
                    for item in devices
                    if item["Açık portlar"] != "Yok"
                }
                if probe_candidates:
                    selected_label = st.selectbox(
                        "Bağlantı testi yapılacak cihaz",
                        list(probe_candidates),
                        help="Yalnızca bu taramada açık bulunduğu görülen portlardan birini seçin.",
                    )
                    selected_device = probe_candidates[selected_label]
                    selected_port = st.selectbox(
                        "Test edilecek açık port",
                        [int(port) for port in selected_device["Açık portlar"].split(", ")],
                    )
                    if st.button(
                        "Güvenli bağlantı testi",
                        disabled=not permitted,
                        help="HTTP portlarında yalnızca HEAD / başlığı sorgulanır; RTSP/video akışı açılmaz.",
                    ):
                        try:
                            with st.spinner("Port bağlantısı kontrol ediliyor..."):
                                st.json(probe_open_port(selected_device["IP"], selected_port))
                        except (OSError, RuntimeError, ValueError) as exc:
                            st.warning(f"Bağlantı testi tamamlanamadı: {exc}")
            else:
                st.info("ARP tablosunda eşleşen cihaz bulunamadı.")
        st.caption("Üretici kaynağı tabloda gösterilir. Rastgele MAC, AP izolasyonu, ICMP engeli ve güvenlik duvarları sonuçları etkiler. Açık port veya üretici eşleşmesi kamera kanıtı değildir; risk puanı yalnızca önceliklendirme içindir.")

if radio_tab.open:
    with radio_tab:
        st.header("Sinyal radarı")
        st.caption("Ağlara bağlanmadan çevrede görülen Wi-Fi erişim noktalarını ve BLE yayınlarını tarar.")
        st.session_state.rf_permitted = st.checkbox(
            "Bu ortamda RF taraması ve sinyal ile arama yapma yetkim var",
            key="rf_permission_checkbox",
        )
        wifi = st.checkbox("Wi-Fi", value=True)
        ble = st.checkbox("Bluetooth Low Energy", value=True)
        only_changes = st.checkbox("Yalnızca referansa göre değişenleri göster")
        delta_min = st.slider("En az mutlak değişim (dB)", 1, 30, 5)
        if st.button("Sinyalleri tara", disabled=not (st.session_state.rf_permitted and (wifi or ble))):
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
        st.caption("Wi-Fi dBm değerleri netsh yüzdesinden yaklaşık hesaplanır. Bu tarama Wi-Fi erişim noktalarını ve BLE yayıncılarını ölçer; yönlendiriciye bağlı Wi-Fi istemcilerinin sinyalini göstermez. Sinyal duvar, anten ve yayın gücünden etkilenir; kesin mesafe vermez.")

        with st.container(border=True):
            st.subheader("Sinyalle yaklaşma")
            st.caption("Son taramada görünen tek bir Wi-Fi erişim noktası veya BLE yayıncısı seçin. Ölçüm yaklaşık 3 saniyede bir yenilenir; daha güçlü sinyalde ses daha sık öter.")
            target_options = {
                f"{item['Tür']} · {item['Ad']} · {item['Adres']}": (item["Tür"], item["Adres"], item["Ad"])
                for item in st.session_state.rf_results
                if item["Tür"] in ("Wi-Fi", "BLE")
            }
            if target_options:
                target_label = st.selectbox(
                    "Aranacak sinyal",
                    list(target_options),
                    disabled=st.session_state.approach_tracking,
                    key="approach_target_label",
                )
                if st.session_state.approach_tracking:
                    if st.button("Sinyal ile aramayı durdur"):
                        st.session_state.approach_tracking = False
                        st.session_state.approach_target = None
                        st.session_state.approach_rssi = None
                        st.rerun()
                    approach_tracking_view()
                elif st.button(
                    "Sinyal ile aramayı başlat",
                    disabled=not st.session_state.rf_permitted,
                ):
                    st.session_state.approach_target = target_options[target_label]
                    st.session_state.approach_tracking = True
                    st.session_state.approach_rssi = None
                    st.rerun()
            else:
                st.info("Önce izin kutusunu işaretleyip sinyalleri tarayın; sonra aranacak hedefi seçebilirsiniz.")


@st.fragment(run_every=0.25 if st.session_state.camera is not None else None)
def camera_view():
    capture = st.session_state.camera
    if capture is None:
        return
    ok, frame = capture.read()
    if not ok:
        capture.release()
        st.session_state.camera = None
        st.session_state.camera_backend = None
        st.error("Kameradan kare okunamadı; kamera kapatıldı.")
        return
    mean, deviation = cv2.meanStdDev(frame)
    blue, green, red = mean.ravel()[:3]
    if float(deviation.max()) < 1 and green > max(blue, red) + 30:
        st.warning(
            "Seçilen kamera aygıtı kaynaktan tek renk yeşil kare veriyor. DroidCam kullanıyorsanız "
            "telefondaki DroidCam uygulamasında yayını başlatın; Windows DroidCam istemcisinde "
            "canlı görüntü geldiğini, telefon kamera izninin açık olduğunu ve başka bir uygulamanın "
            "kamerayı kullanmadığını kontrol edin."
        )
        return
    if st.session_state.optical_mode == "Lens parlaması":
        image, count = st.session_state.detector.process(
            frame, st.session_state.brightness, st.session_state.min_area, st.session_state.max_area,
            st.session_state.circularity, st.session_state.consistency
        )
        st.metric("Tutarlı parlama adayı", count)
        _ALERT_BEEPER(
            key="lens_glint_beeper",
            data={"active": count > 0, "mode": "once", "label": "Lens parlaması algılandı", "frequency": 1100},
        )
    else:
        image, count = highlight_ir(frame, st.session_state.ir_brightness)
        st.metric("İşaretli piksel", count)
    st.image(cv2.cvtColor(image, cv2.COLOR_BGR2RGB), channels="RGB")
    if st.session_state.camera_backend:
        st.caption(f"Kullanılan kamera sürücüsü: {st.session_state.camera_backend}")


def available_cameras():
    backends = [cv2.CAP_MSMF, cv2.CAP_DSHOW] if sys.platform == "win32" else [cv2.CAP_ANY]
    cameras = {}
    for backend in backends:
        try:
            devices = enumerate_cameras(backend)
        except (OSError, RuntimeError, cv2.error):
            continue
        for device in devices:
            backend_name = cv2.videoio_registry.getBackendName(device.backend)
            label = f"{device.name} — {backend_name} (indeks {device.index})"
            cameras[label] = (device.index, device.backend)
    return cameras


def open_camera(index, backend):
    backends = [backend]
    if sys.platform == "win32":
        backends.extend(item for item in (cv2.CAP_MSMF, cv2.CAP_DSHOW) if item != backend)
    for candidate_backend in backends:
        capture = cv2.VideoCapture(index, candidate_backend)
        if capture.isOpened():
            ok, _ = capture.read()
            if ok:
                return capture, candidate_backend
        capture.release()
    raise RuntimeError("Seçilen kamera açılamadı veya görüntü vermedi. DroidCam istemcisini kontrol edin.")


@st.fragment(run_every=0.5 if st.session_state.listener is not None else None)
def sensor_view():
    listener = st.session_state.listener
    if listener is None:
        return
    samples, baseline, error = listener.snapshot()
    if error:
        st.warning(error)
    if not samples:
        _ALERT_BEEPER(
            key="magnetic_deviation_beeper",
            data={"active": False, "mode": "repeat", "label": "Manyetik sapma"},
        )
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
    deviation = abs(magnitude - baseline) if baseline is not None else 0.0
    threshold = st.session_state.mag_threshold
    magnetic_alert = time.time() - timestamp <= 5 and baseline is not None and deviation >= threshold
    if magnetic_alert:
        st.error("Manyetik alan sapması algılandı.")
    _ALERT_BEEPER(
        key="magnetic_deviation_beeper",
        data={
            "active": magnetic_alert,
            "mode": "repeat",
            "period": magnetic_beep_period(deviation, threshold),
            "frequency": min(1050, 620 + deviation * 4),
            "label": "Manyetik sapma",
        },
    )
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
            cameras = available_cameras()
            camera_labels = list(cameras)
            droidcam_default = next(
                (index for index, label in enumerate(camera_labels) if "droidcam" in label.casefold()),
                0,
            )
            camera_label = st.selectbox(
                "Kamera aygıtı",
                options=camera_labels,
                index=droidcam_default if camera_labels else None,
                disabled=st.session_state.camera is not None,
                placeholder="Kamera bulunamadı",
                help="Aygıt adı ve Windows kamera sürücüsü listelenir. DroidCam görünmüyorsa istemciyi açıp telefonu bağlayın, sonra listeyi yenileyin.",
            )
            if st.button("Kamera listesini yenile", disabled=st.session_state.camera is not None):
                st.rerun()
            if not camera_labels:
                st.warning("Kamera aygıtı bulunamadı. DroidCam istemcisini açıp telefonu bağlayın ve listeyi yenileyin.")
            if st.session_state.optical_mode == "Lens parlaması":
                st.slider("Parlaklık eşiği", 245, 254, 245, key="brightness")
                st.slider("En küçük alan (piksel²)", 1, 100, 3, key="min_area")
                st.slider("En büyük alan (piksel²)", 101, 2000, 300, key="max_area")
                st.slider("En az dairesellik", 0.70, 0.98, 0.70, 0.01, key="circularity")
                st.slider("Ardışık kare sayısı", 2, 15, 3, key="consistency")
            else:
                st.slider("Mor alan parlaklığı", 20, 255, 100, key="ir_brightness")
            if st.session_state.camera is None:
                if st.button("Kamerayı başlat", disabled=not camera_label):
                    try:
                        index, backend = cameras[camera_label]
                        capture, actual_backend = open_camera(index, backend)
                        st.session_state.camera = capture
                        st.session_state.camera_backend = cv2.videoio_registry.getBackendName(actual_backend)
                        st.session_state.detector = GlintDetector()
                        st.rerun()
                    except (OSError, RuntimeError) as exc:
                        st.error(f"{exc} Windows kamera gizlilik izinlerini de kontrol edin.")
            elif st.button("Kamerayı durdur"):
                st.session_state.camera.release()
                st.session_state.camera = None
                st.session_state.camera_backend = None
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

