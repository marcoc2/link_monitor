import sqlite3
import os
from datetime import datetime

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "monitor.db")

def get_db_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def _ensure_column(cursor, table, column, decl):
    """Adiciona uma coluna se ela ainda não existir (migração leve)."""
    existing = [row[1] for row in cursor.execute(f"PRAGMA table_info({table})")]
    if column not in existing:
        cursor.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")

def init_db():
    conn = get_db_connection()
    cursor = conn.cursor()

    # Tabela de testes de velocidade
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS speed_tests (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        timestamp TEXT NOT NULL,
        download_mbps REAL NOT NULL,
        upload_mbps REAL NOT NULL,
        ping_ms REAL NOT NULL,
        jitter_ms REAL,
        packet_loss REAL,
        server_name TEXT,
        server_id INTEGER
    )
    """)

    # Tabela de pings contínuos
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS ping_tests (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        timestamp TEXT NOT NULL,
        latency_ms REAL,
        jitter_ms REAL,
        packet_loss REAL,
        success INTEGER NOT NULL
    )
    """)

    # Migração: garante as colunas novas em bancos antigos
    _ensure_column(cursor, "ping_tests", "jitter_ms", "REAL")
    _ensure_column(cursor, "ping_tests", "packet_loss", "REAL")

    # Tabela de quedas de conexão
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS outages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        start_time TEXT NOT NULL,
        end_time TEXT,
        duration_seconds REAL
    )
    """)

    # Tabela de configurações
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS settings (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    )
    """)

    # Configurações padrão
    default_settings = [
        ("contracted_speed", "250"),
        ("speedtest_interval_minutes", "60"),
        ("ping_target", "1.1.1.1"),
        ("ping_interval_seconds", "10"),
        # Alvos de ping (separados por vírgula): só é "queda" se TODOS falharem
        ("ping_targets", "1.1.1.1,8.8.8.8"),
        # Nº de pacotes por sondagem (>1 permite calcular jitter e perda)
        ("ping_packets", "5"),
        # Só abre um outage após N sondagens falhas consecutivas
        ("outage_failure_threshold", "3"),
        # Servidor fixo do speedtest ("" = automático). Use ./speedtest --servers
        ("speedtest_server_id", "")
    ]

    for key, value in default_settings:
        cursor.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (key, value))

    conn.commit()
    conn.close()

def get_setting(key, default=None):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT value FROM settings WHERE key = ?", (key,))
    row = cursor.fetchone()
    conn.close()
    if row:
        return row["value"]
    return default

def set_setting(key, value):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, str(value)))
    conn.commit()
    conn.close()

if __name__ == "__main__":
    init_db()
    print("Banco de dados inicializado com sucesso em:", DB_PATH)
