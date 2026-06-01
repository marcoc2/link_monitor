import os
import asyncio
from contextlib import asynccontextmanager
from typing import Optional
from datetime import datetime, timezone, timedelta
from fastapi import FastAPI, BackgroundTasks, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
import db
import monitor

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Inicialização única no startup do servidor (evita workers duplicados)
    db.init_db()
    monitor.start_background_workers()
    yield

app = FastAPI(title="Link Monitor API", version="1.1", lifespan=lifespan)

class SettingsUpdate(BaseModel):
    contracted_speed: float
    speedtest_interval_minutes: int
    ping_target: str
    ping_interval_seconds: int
    # Campos novos opcionais: só são gravados se enviados (não quebram o front antigo)
    ping_targets: Optional[str] = None
    ping_packets: Optional[int] = None
    outage_failure_threshold: Optional[int] = None
    speedtest_server_id: Optional[str] = None

# API endpoints

@app.get("/api/status")
def get_status():
    conn = db.get_db_connection()
    cursor = conn.cursor()
    
    # 1. Status atual (último ping)
    cursor.execute("SELECT success, latency_ms, timestamp FROM ping_tests ORDER BY id DESC LIMIT 1")
    last_ping = cursor.fetchone()
    is_online = bool(last_ping["success"]) if last_ping else False
    current_latency = last_ping["latency_ms"] if last_ping else None
    
    # 2. Configurações atuais
    contracted_speed = float(db.get_setting("contracted_speed", "250"))
    
    # 3. Estatísticas das últimas 24 horas
    day_ago = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
    
    # Uptime e perda de pacotes geral
    cursor.execute("""
        SELECT
            COUNT(*) as total,
            SUM(CASE WHEN success = 1 THEN 1 ELSE 0 END) as success,
            AVG(packet_loss) as avg_loss,
            AVG(jitter_ms) as avg_jitter
        FROM ping_tests
        WHERE timestamp >= ?
    """, (day_ago,))
    ping_stats = cursor.fetchone()

    total_pings = ping_stats["total"] or 0
    success_pings = ping_stats["success"] or 0
    uptime_pct = (success_pings / total_pings * 100.0) if total_pings > 0 else 100.0
    # Perda real média por sondagem (sondagens de 5 pacotes); outage total conta como 100%
    packet_loss_pct = ping_stats["avg_loss"] if ping_stats["avg_loss"] is not None else 0.0
    avg_jitter_ms = ping_stats["avg_jitter"] or 0.0
    
    # Velocidades e latência dos testes de velocidade (últimas 24h)
    cursor.execute("""
        SELECT 
            AVG(download_mbps) as avg_down,
            AVG(upload_mbps) as avg_up,
            AVG(ping_ms) as avg_ping,
            MIN(download_mbps) as min_down,
            COUNT(*) as count
        FROM speed_tests
        WHERE timestamp >= ?
    """, (day_ago,))
    speed_stats = cursor.fetchone()
    
    avg_down = speed_stats["avg_down"] or 0.0
    avg_up = speed_stats["avg_up"] or 0.0
    avg_ping = speed_stats["avg_ping"] or 0.0
    min_down = speed_stats["min_down"] or 0.0
    speedtest_count = speed_stats["count"] or 0
    
    # Quantidade de testes de velocidade abaixo de 40% do contratado (mínimo instantâneo exigido pela Anatel)
    min_legal_speed = contracted_speed * 0.4
    cursor.execute("""
        SELECT COUNT(*) as count 
        FROM speed_tests 
        WHERE timestamp >= ? AND download_mbps < ?
    """, (day_ago, min_legal_speed))
    below_min_count = cursor.fetchone()["count"] or 0
    below_min_pct = (below_min_count / speedtest_count * 100.0) if speedtest_count > 0 else 0.0
    
    # 4. Outages ativas ou recentes
    cursor.execute("""
        SELECT COUNT(*) as count, SUM(duration_seconds) as total_duration
        FROM outages 
        WHERE start_time >= ?
    """, (day_ago,))
    outage_stats = cursor.fetchone()
    outage_count = outage_stats["count"] or 0
    total_downtime_sec = outage_stats["total_duration"] or 0.0
    
    conn.close()
    
    return {
        "is_online": is_online,
        "current_latency_ms": current_latency,
        "contracted_speed_mbps": contracted_speed,
        "uptime_pct": round(uptime_pct, 2),
        "packet_loss_pct": round(packet_loss_pct, 2),
        "avg_jitter_ms": round(avg_jitter_ms, 2),
        "avg_download_mbps": round(avg_down, 2),
        "avg_upload_mbps": round(avg_up, 2),
        "avg_ping_ms": round(avg_ping, 2),
        "min_download_mbps": round(min_down, 2),
        "below_min_legal_pct": round(below_min_pct, 2),
        "outage_count_24h": outage_count,
        "total_downtime_seconds_24h": round(total_downtime_sec, 1)
    }

@app.get("/api/history")
def get_history():
    conn = db.get_db_connection()
    cursor = conn.cursor()
    
    day_ago = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
    
    # 1. Histórico de testes de velocidade (últimos 50)
    cursor.execute("""
        SELECT timestamp, download_mbps, upload_mbps, ping_ms, jitter_ms, packet_loss, server_name
        FROM speed_tests
        ORDER BY timestamp DESC
        LIMIT 50
    """)
    speed_rows = cursor.fetchall()
    speed_history = [dict(row) for row in speed_rows]
    
    # 2. Histórico de pings agrupados por 10 minutos (últimas 24 horas) para os gráficos
    # Para agrupar no SQLite, podemos truncar o timestamp no formato YYYY-MM-DDTHH:MM:00
    cursor.execute("""
        SELECT
            strftime('%Y-%m-%dT%H:%M:00', timestamp) as time_group,
            AVG(latency_ms) as avg_latency,
            AVG(jitter_ms) as avg_jitter,
            AVG(packet_loss) as packet_loss
        FROM ping_tests
        WHERE timestamp >= ?
        GROUP BY time_group
        ORDER BY time_group ASC
    """, (day_ago,))
    ping_rows = cursor.fetchall()
    ping_history = [
        {
            "timestamp": row["time_group"] + "Z",
            "latency_ms": round(row["avg_latency"], 2) if row["avg_latency"] is not None else 0.0,
            "jitter_ms": round(row["avg_jitter"], 2) if row["avg_jitter"] is not None else 0.0,
            "packet_loss_pct": round(row["packet_loss"], 2) if row["packet_loss"] is not None else 0.0
        }
        for row in ping_rows
    ]
    
    conn.close()
    
    return {
        "speed_tests": speed_history,
        "ping_history_grouped": ping_history
    }

@app.get("/api/outages")
def get_outages():
    conn = db.get_db_connection()
    cursor = conn.cursor()
    
    # Retorna as últimas 30 quedas registradas
    cursor.execute("""
        SELECT start_time, end_time, duration_seconds
        FROM outages
        ORDER BY start_time DESC
        LIMIT 30
    """)
    rows = cursor.fetchall()
    outages = [dict(row) for row in rows]
    conn.close()
    return outages

@app.get("/api/settings")
def get_settings():
    return {
        "contracted_speed": float(db.get_setting("contracted_speed", "250")),
        "speedtest_interval_minutes": int(db.get_setting("speedtest_interval_minutes", "60")),
        "ping_target": db.get_setting("ping_target", "1.1.1.1"),
        "ping_interval_seconds": int(db.get_setting("ping_interval_seconds", "10")),
        "ping_targets": db.get_setting("ping_targets", "1.1.1.1,8.8.8.8"),
        "ping_packets": int(db.get_setting("ping_packets", "5")),
        "outage_failure_threshold": int(db.get_setting("outage_failure_threshold", "3")),
        "speedtest_server_id": db.get_setting("speedtest_server_id", "")
    }

@app.post("/api/settings")
def update_settings(settings: SettingsUpdate):
    db.set_setting("contracted_speed", settings.contracted_speed)
    db.set_setting("speedtest_interval_minutes", settings.speedtest_interval_minutes)
    db.set_setting("ping_target", settings.ping_target)
    db.set_setting("ping_interval_seconds", settings.ping_interval_seconds)
    # Campos novos: só grava o que foi enviado (preserva o valor atual se omitido)
    if settings.ping_targets is not None:
        db.set_setting("ping_targets", settings.ping_targets)
    if settings.ping_packets is not None:
        db.set_setting("ping_packets", settings.ping_packets)
    if settings.outage_failure_threshold is not None:
        db.set_setting("outage_failure_threshold", settings.outage_failure_threshold)
    if settings.speedtest_server_id is not None:
        db.set_setting("speedtest_server_id", settings.speedtest_server_id)
    return {"message": "Configurações salvas com sucesso!"}

@app.post("/api/test-now")
async def trigger_test_now():
    # Executa o teste de velocidade de forma assíncrona usando o threadpool do executor padrão
    loop = asyncio.get_event_loop()
    try:
        result = await loop.run_in_executor(None, monitor.run_speed_test)
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Erro ao executar o teste de velocidade: {e}")

# Criar a pasta static se não existir
os.makedirs(os.path.join(os.path.dirname(os.path.abspath(__file__)), "static"), exist_ok=True)

# Servir os arquivos estáticos do frontend (dashboard)
app.mount("/", StaticFiles(directory=os.path.join(os.path.dirname(os.path.abspath(__file__)), "static"), html=True), name="static")

if __name__ == "__main__":
    import uvicorn
    # Executar servidor FastAPI (sem reload: reload reinicia/reimporta e duplica workers)
    uvicorn.run(app, host="0.0.0.0", port=8000)
