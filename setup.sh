#!/bin/bash
set -e

echo "=== Configurando o Link Monitor ==="

# 1. Criando o venv se não existir
if [ ! -d ".venv" ]; then
    echo "Criando o ambiente virtual (.venv)..."
    python3 -m venv .venv
else
    echo "Ambiente virtual (.venv) já existe."
fi

# 2. Ativando venv e instalando dependências
echo "Instalando dependências do Python..."
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements.txt

# 3. Baixando o Speedtest CLI oficial
if [ ! -f "./speedtest" ]; then
    echo "Baixando o Speedtest CLI oficial da Ookla..."
    curl -s -L "https://install.speedtest.net/app/cli/ookla-speedtest-1.2.0-linux-x86_64.tgz" -o speedtest.tgz
    echo "Extraindo executável..."
    tar -xzf speedtest.tgz speedtest
    rm speedtest.tgz
    chmod +x speedtest
    echo "Speedtest CLI instalado com sucesso localmente."
else
    echo "Speedtest CLI já está instalado."
fi

# 4. Aceitando a licença do speedtest para verificar se funciona
echo "Validando instalação do Speedtest..."
./speedtest --version

echo "=== Setup concluído com sucesso! ==="
