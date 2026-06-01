import subprocess
import re
import json
import time
import os
import threading
from datetime import datetime, timezone
import httpx
import db

# Estado da detecção de quedas (o worker de ping é o único caller contínuo)
_consecutive_failures = 0
_first_failure_time = None

def _ping_one(target, packets):
    """Sonda um alvo com N pacotes. Retorna dict com latência/jitter/perda
    ou None se o alvo ficou totalmente inalcançável."""
    try:
        result = subprocess.run(
            # -i 0.2: 200ms entre pacotes (mínimo permitido sem root)
            ["ping", "-c", str(packets), "-i", "0.2", "-W", "2", target],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=packets * 2 + 8
        )
    except Exception:
        return None

    out = result.stdout
    recv_match = re.search(r"(\d+) received", out)
    received = int(recv_match.group(1)) if recv_match else 0
    if received == 0:
        return None  # alvo inalcançável

    loss_match = re.search(r"([\d.]+)% packet loss", out)
    loss = float(loss_match.group(1)) if loss_match else 0.0

    # rtt min/avg/max/mdev = .../avg/.../mdev ms  → avg = latência, mdev = jitter
    rtt_match = re.search(r"min/avg/max/mdev = [\d.]+/([\d.]+)/[\d.]+/([\d.]+)", out)
    if rtt_match:
        latency = float(rtt_match.group(1))
        jitter = float(rtt_match.group(2))
    else:
        times = [float(x) for x in re.findall(r"time=([\d.]+)", out)]
        latency = sum(times) / len(times) if times else 0.0
        jitter = 0.0

    return {"latency": latency, "jitter": jitter, "loss": loss}

def run_ping_test():
    global _consecutive_failures, _first_failure_time

    targets_raw = db.get_setting("ping_targets", "1.1.1.1,8.8.8.8")
    targets = [t.strip() for t in targets_raw.split(",") if t.strip()] or ["1.1.1.1"]
    packets = int(db.get_setting("ping_packets", "5"))
    threshold = int(db.get_setting("outage_failure_threshold", "3"))
    timestamp = datetime.now(timezone.utc).isoformat()

    # Link está "up" se QUALQUER alvo responder. Usamos as estatísticas do
    # primeiro alvo que respondeu (ordem da lista = prioridade).
    probe = None
    for target in targets:
        probe = _ping_one(target, packets)
        if probe:
            break

    conn = db.get_db_connection()
    cursor = conn.cursor()

    if probe:
        cursor.execute(
            "INSERT INTO ping_tests (timestamp, latency_ms, jitter_ms, packet_loss, success) VALUES (?, ?, ?, ?, ?)",
            (timestamp, probe["latency"], probe["jitter"], probe["loss"], 1)
        )

        # Link de volta: zera contador e fecha qualquer queda ativa
        _consecutive_failures = 0
        _first_failure_time = None
        cursor.execute("SELECT id, start_time FROM outages WHERE end_time IS NULL")
        active_outage = cursor.fetchone()
        if active_outage:
            start_dt = datetime.fromisoformat(active_outage["start_time"])
            end_dt = datetime.now(timezone.utc)
            duration = (end_dt - start_dt).total_seconds()
            cursor.execute(
                "UPDATE outages SET end_time = ?, duration_seconds = ? WHERE id = ?",
                (end_dt.isoformat(), duration, active_outage["id"])
            )

        conn.commit()
        conn.close()
        return probe["latency"], True
    else:
        # Todos os alvos falharam nesta sondagem
        cursor.execute(
            "INSERT INTO ping_tests (timestamp, latency_ms, jitter_ms, packet_loss, success) VALUES (?, ?, ?, ?, ?)",
            (timestamp, None, None, 100.0, 0)
        )

        _consecutive_failures += 1
        if _first_failure_time is None:
            _first_failure_time = timestamp

        # Só abre outage após N falhas consecutivas (evita falso positivo de 1 pacote)
        if _consecutive_failures >= threshold:
            cursor.execute("SELECT id FROM outages WHERE end_time IS NULL")
            if not cursor.fetchone():
                cursor.execute(
                    "INSERT INTO outages (start_time, end_time, duration_seconds) VALUES (?, NULL, NULL)",
                    (_first_failure_time,)  # início = primeira falha, não a N-ésima
                )

        conn.commit()
        conn.close()
        return None, False

def run_http_speed_test():
    # Medição de velocidade alternativa via HTTPS usando o CDN da Cloudflare
    download_url = "https://speed.cloudflare.com/__down?bytes=25000000"  # 25 MB
    upload_url = "https://speed.cloudflare.com/__up"
    
    download_mbps = 0.0
    upload_mbps = 0.0
    ping_ms = 0.0
    jitter_ms = 0.0
    packet_loss = 0.0
    
    # 1. Medir latência inicial com HTTP GET
    try:
        t_start = time.perf_counter()
        with httpx.Client() as client:
            client.get("https://speed.cloudflare.com/", timeout=5.0)
        ping_ms = (time.perf_counter() - t_start) * 1000.0
    except Exception:
        ping_ms = 0.0
        
    # 2. Testar Download
    try:
        t_start = time.perf_counter()
        bytes_received = 0
        with httpx.Client() as client:
            with client.stream("GET", download_url, timeout=20.0) as r:
                r.raise_for_status()
                for chunk in r.iter_bytes(chunk_size=65536):
                    bytes_received += len(chunk)
        t_end = time.perf_counter()
        duration = t_end - t_start
        if duration > 0:
            download_mbps = (bytes_received * 8) / (duration * 1000000.0)
    except Exception as e:
        print(f"[HTTP Speedtest] Erro no Download: {e}")
        
    # 3. Testar Upload
    try:
        # Corpo de dados fictícios para upload (10 MB)
        dummy_data = b"\x00" * 10000000
        t_start = time.perf_counter()
        with httpx.Client() as client:
            r = client.post(upload_url, content=dummy_data, timeout=20.0)
            r.raise_for_status()
        t_end = time.perf_counter()
        duration = t_end - t_start
        if duration > 0:
            upload_mbps = (len(dummy_data) * 8) / (duration * 1000000.0)
    except Exception as e:
        print(f"[HTTP Speedtest] Erro no Upload: {e}")
        
    return {
        "download_mbps": download_mbps,
        "upload_mbps": upload_mbps,
        "ping_ms": ping_ms,
        "jitter_ms": jitter_ms,
        "packet_loss": packet_loss,
        "server_name": "Cloudflare CDN (HTTP Fallback)",
        "server_id": 0
    }

def run_speed_test():
    timestamp = datetime.now(timezone.utc).isoformat()
    res = None
    
    # 1. Tentar Speedtest CLI oficial da Ookla
    try:
        speedtest_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "speedtest")
        if not os.path.exists(speedtest_path):
            speedtest_path = "speedtest"

        cmd = [speedtest_path, "--accept-license", "--accept-gdpr", "--format=json"]
        # Servidor fixo torna a série temporal comparável (variação = provedor, não o servidor)
        server_id = (db.get_setting("speedtest_server_id", "") or "").strip()
        if server_id:
            cmd += ["--server-id", server_id]

        result = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=60
        )
        
        if result.returncode == 0:
            data = json.loads(result.stdout)
            download_mbps = data["download"]["bandwidth"] * 8 / 1000000.0
            upload_mbps = data["upload"]["bandwidth"] * 8 / 1000000.0
            ping_ms = data["ping"]["latency"]
            jitter_ms = data["ping"].get("jitter", 0.0)
            packet_loss = data.get("packetLoss", 0.0)
            server_name = data["server"]["name"]
            server_id = data["server"]["id"]
            
            res = {
                "download_mbps": download_mbps,
                "upload_mbps": upload_mbps,
                "ping_ms": ping_ms,
                "jitter_ms": jitter_ms,
                "packet_loss": packet_loss,
                "server_name": server_name,
                "server_id": server_id
            }
        else:
            raise Exception(f"Ookla Speedtest falhou com código {result.returncode}: {result.stderr}")
            
    except Exception as e:
        print(f"[Monitor] Ookla Speedtest não pôde ser executado. Iniciando fallback HTTP: {e}")
        res = run_http_speed_test()
        
    # Salvar no banco de dados
    conn = db.get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        """
        INSERT INTO speed_tests 
        (timestamp, download_mbps, upload_mbps, ping_ms, jitter_ms, packet_loss, server_name, server_id)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            timestamp,
            res["download_mbps"],
            res["upload_mbps"],
            res["ping_ms"],
            res["jitter_ms"],
            res["packet_loss"],
            res["server_name"],
            res["server_id"]
        )
    )
    conn.commit()
    conn.close()
    return res

def ping_worker_loop():
    print("[Monitor] Ping Worker iniciado.")
    while True:
        try:
            ping_interval = int(db.get_setting("ping_interval_seconds", "10"))
            run_ping_test()
            time.sleep(ping_interval)
        except Exception as e:
            print(f"[Monitor] Erro no Ping Worker: {e}")
            time.sleep(5)

def speedtest_worker_loop():
    print("[Monitor] Speedtest Worker iniciado.")
    # Aguarda 10 segundos antes do primeiro teste automático para não congestionar a inicialização
    time.sleep(10)
    while True:
        try:
            interval_minutes = int(db.get_setting("speedtest_interval_minutes", "60"))
            print(f"[Monitor] Executando Speedtest automático...")
            run_speed_test()
            print(f"[Monitor] Speedtest automático finalizado. Próximo em {interval_minutes} minutos.")
            # Dorme em partes para responder rapidamente a reinicializações
            for _ in range(interval_minutes * 6):
                time.sleep(10)
        except Exception as e:
            print(f"[Monitor] Erro no Speedtest Worker: {e}")
            time.sleep(60)

_workers_started = False

def start_background_workers():
    # Guard: garante 1 ping worker + 1 speedtest worker, mesmo se chamado mais de uma vez
    global _workers_started
    if _workers_started:
        print("[Monitor] Workers já iniciados — ignorando chamada duplicada.")
        return
    _workers_started = True
    t_ping = threading.Thread(target=ping_worker_loop, daemon=True)
    t_speed = threading.Thread(target=speedtest_worker_loop, daemon=True)
    t_ping.start()
    t_speed.start()

if __name__ == "__main__":
    db.init_db()
    print("Iniciando testes manuais para validação...")
    print("Testando Ping...")
    latency, success = run_ping_test()
    print(f"Resultado do Ping: Latência={latency}ms, Sucesso={success}")
    
    print("Testando Speedtest...")
    res = run_speed_test()
    print("Resultado do Speedtest:", res)
