# Link Monitor

Monitor de **banda** e **disponibilidade** da conexão de internet. Roda contínuo,
registra latência/jitter/perda de pacotes e testes de velocidade periódicos, e expõe
um dashboard web com estatísticas das últimas 24h (uptime, quedas, velocidade média
e quanto ficou abaixo do mínimo legal da Anatel — 40% do contratado).

## Como funciona

Dois workers em background gravam num SQLite (`monitor.db`):

| Medição | Frequência (default) | Como |
|---|---|---|
| **Latência / jitter / perda** | a cada 10s | `ping` de 5 pacotes em múltiplos alvos |
| **Banda** (download/upload) | a cada 60min | Speedtest CLI da Ookla (fallback HTTP via Cloudflare) |

- **Quedas (outages):** só são registradas após N sondagens falhas **consecutivas**
  (default 3) e somente se **todos** os alvos de ping falharem — evita falso positivo
  de um pacote perdido.
- **Banda comparável:** fixe um servidor em `speedtest_server_id` para que a variação
  ao longo do tempo reflita o provedor, não o servidor sorteado.

## Setup

```bash
./setup.sh          # cria .venv, instala deps e baixa o Speedtest CLI da Ookla
.venv/bin/python main.py
```

Dashboard em `http://localhost:8000`. API em `/api/status`, `/api/history`,
`/api/outages`, `/api/settings`.

## Configurações

Ajustáveis pelo dashboard ou via `POST /api/settings`:

| Chave | Default | Descrição |
|---|---|---|
| `contracted_speed` | `250` | Velocidade contratada (Mbps) |
| `speedtest_interval_minutes` | `60` | Intervalo entre testes de banda |
| `speedtest_server_id` | `""` | Servidor fixo do speedtest (`./speedtest --servers`) |
| `ping_targets` | `1.1.1.1,8.8.8.8` | Alvos de ping (vírgula); queda só se todos falharem |
| `ping_packets` | `5` | Pacotes por sondagem |
| `ping_interval_seconds` | `10` | Intervalo entre sondagens |
| `outage_failure_threshold` | `3` | Falhas consecutivas para abrir uma queda |

## Stack

FastAPI + Uvicorn, SQLite, Speedtest CLI (Ookla). Frontend estático em `static/`.
