// Instâncias dos gráficos
let speedChart = null;
let latencyChart = null;

// Configuração padrão
let currentSettings = {
    contracted_speed: 250,
    speedtest_interval_minutes: 60,
    ping_target: "1.1.1.1",
    ping_interval_seconds: 10
};

document.addEventListener("DOMContentLoaded", () => {
    // Inicializar carregamento de dados
    initApp();

    // Configurar Event Listeners
    setupEventListeners();

    // Atualização recorrente a cada 30 segundos
    setInterval(updateDashboardMetrics, 30000);
});

async function initApp() {
    await loadSettings();
    await updateDashboardMetrics();
}

// ==========================================
// Comunicação com a API
// ==========================================

async function loadSettings() {
    try {
        const response = await fetch("/api/settings");
        if (response.ok) {
            currentSettings = await response.json();
            // Preencher campos do modal
            document.getElementById("input-contracted").value = currentSettings.contracted_speed;
            document.getElementById("input-speedtest-interval").value = currentSettings.speedtest_interval_minutes;
            document.getElementById("input-ping-target").value = currentSettings.ping_target;
            document.getElementById("input-ping-interval").value = currentSettings.ping_interval_seconds;

            // Atualizar o subtítulo do card de download contratado
            document.getElementById("kpi-download-sub").innerText = `Contratado: ${currentSettings.contracted_speed} Mbps`;
        }
    } catch (error) {
        console.error("Erro ao carregar configurações:", error);
    }
}

async function updateDashboardMetrics() {
    try {
        // 1. Status Geral (Online/Offline e Métricas SLA)
        const statusRes = await fetch("/api/status");
        if (!statusRes.ok) throw new Error("Erro ao buscar status");
        const statusData = await statusRes.json();
        updateKPIs(statusData);

        // 2. Histórico para os Gráficos e Tabelas
        const historyRes = await fetch("/api/history");
        if (!historyRes.ok) throw new Error("Erro ao buscar histórico");
        const historyData = await historyRes.json();
        
        updateSpeedTestsTable(historyData.speed_tests);
        renderSpeedChart(historyData.speed_tests);
        renderLatencyChart(historyData.ping_history_grouped);

        // 3. Registro de Quedas (Outages)
        const outagesRes = await fetch("/api/outages");
        if (outagesRes.ok) {
            const outagesData = await outagesRes.json();
            updateOutagesTable(outagesData);
        }

    } catch (error) {
        console.error("Erro ao atualizar métricas:", error);
    }
}

// ==========================================
// Atualização de Componentes UI
// ==========================================

function updateKPIs(data) {
    // Status do Link
    const statusIndicator = document.getElementById("connection-status");
    const statusText = statusIndicator.querySelector(".status-text");
    
    if (data.is_online) {
        statusIndicator.className = "status-indicator online";
        statusText.innerText = `Online (${data.current_latency_ms ? data.current_latency_ms.toFixed(1) : 0} ms)`;
    } else {
        statusIndicator.className = "status-indicator offline";
        statusText.innerText = "Offline";
    }

    // Uptime
    document.getElementById("kpi-uptime").innerText = `${data.uptime_pct}%`;
    const uptimeCard = document.getElementById("kpi-uptime").parentElement;
    if (data.uptime_pct < 98.0) {
        uptimeCard.style.borderLeft = "4px solid var(--status-offline)";
    } else if (data.uptime_pct < 99.5) {
        uptimeCard.style.borderLeft = "4px solid var(--status-warning)";
    } else {
        uptimeCard.style.borderLeft = "none";
    }

    // Download médio
    document.getElementById("kpi-download").innerText = `${data.avg_download_mbps} Mbps`;
    const downloadCard = document.getElementById("kpi-download").parentElement;
    const downloadSub = document.getElementById("kpi-download-sub");
    const downPct = data.contracted_speed_mbps > 0 ? ((data.avg_download_mbps / data.contracted_speed_mbps) * 100).toFixed(1) : 0;
    
    if (data.avg_download_mbps < data.contracted_speed_mbps * 0.8) { // Abaixo de 80%
        downloadCard.style.borderLeft = "4px solid var(--status-offline)";
        downloadSub.innerHTML = `<span class="text-danger">Contratado: ${data.contracted_speed_mbps} Mbps | Média: ${downPct}% (Mínimo Anatel: 80% ⚠️)</span>`;
    } else {
        downloadCard.style.borderLeft = "none";
        downloadSub.innerHTML = `<span class="text-success">Contratado: ${data.contracted_speed_mbps} Mbps | Média: ${downPct}% (Mínimo Anatel: 80% ✓)</span>`;
    }

    // Upload médio
    document.getElementById("kpi-upload").innerText = `${data.avg_upload_mbps} Mbps`;

    // Latência e perda de pacotes
    document.getElementById("kpi-latency").innerText = `${data.avg_ping_ms} ms`;
    document.getElementById("kpi-packet-loss").innerText = `Perda: ${data.packet_loss_pct}%`;
    const latencyCard = document.getElementById("kpi-latency").parentElement;
    if (data.packet_loss_pct > 2.0) { // Perda de pacotes preocupante
        latencyCard.style.borderLeft = "4px solid var(--status-warning)";
    } else {
        latencyCard.style.borderLeft = "none";
    }

    // Preencher campos ocultos do relatório para impressão
    document.getElementById("print-uptime").innerText = `${data.uptime_pct}%`;
    document.getElementById("print-contracted").innerText = `${data.contracted_speed_mbps} Mbps`;
    document.getElementById("print-avg-down").innerText = `${data.avg_download_mbps} Mbps`;
    document.getElementById("print-avg-up").innerText = `${data.avg_upload_mbps} Mbps`;
    document.getElementById("print-avg-ping").innerText = `${data.avg_ping_ms} ms`;
    document.getElementById("print-packet-loss").innerText = `${data.packet_loss_pct}%`;
    document.getElementById("print-outages-count").innerText = `${data.outage_count_24h}`;
    document.getElementById("print-downtime").innerText = formatDuration(data.total_downtime_seconds_24h);
    document.getElementById("print-min-down").innerText = `${data.min_download_mbps} Mbps`;
    document.getElementById("print-below-legal").innerText = `${data.below_min_legal_pct}%`;
}

function updateSpeedTestsTable(tests) {
    const tableBody = document.querySelector("#speed-tests-table tbody");
    document.getElementById("tests-badge").innerText = `${tests.length} testes`;
    
    if (tests.length === 0) {
        tableBody.innerHTML = `<tr><td colspan="5" class="empty-state">Nenhum teste de velocidade executado ainda.</td></tr>`;
        return;
    }

    let rowsHtml = "";
    tests.forEach(t => {
        const timeStr = formatIsoTime(t.timestamp);
        
        // Regra da Anatel: velocidade instantânea não pode ser inferior a 40%
        const isBelow40 = t.download_mbps < (currentSettings.contracted_speed * 0.4);
        const speedClass = isBelow40 ? "text-danger" : "";
        const lossClass = t.packet_loss > 5.0 ? "text-danger" : (t.packet_loss > 1.0 ? "text-warning" : "text-success");
        
        rowsHtml += `
            <tr>
                <td>${timeStr}</td>
                <td class="${speedClass}">${t.download_mbps.toFixed(1)} Mbps</td>
                <td>${t.upload_mbps.toFixed(1)} Mbps</td>
                <td>${t.ping_ms.toFixed(1)} ms</td>
                <td class="${lossClass}">${t.packet_loss ? t.packet_loss.toFixed(1) : 0}%</td>
            </tr>
        `;
    });
    tableBody.innerHTML = rowsHtml;
}

function updateOutagesTable(outages) {
    const tableBody = document.querySelector("#outages-table tbody");
    document.getElementById("outage-badge").innerText = `${outages.length} quedas`;

    if (outages.length === 0) {
        tableBody.innerHTML = `<tr><td colspan="3" class="empty-state">Nenhuma queda registrada nas últimas 24 horas.</td></tr>`;
        return;
    }

    let rowsHtml = "";
    outages.forEach(o => {
        const startStr = formatIsoTime(o.start_time);
        const endStr = o.end_time ? formatIsoTime(o.end_time) : '<span class="text-danger">Em andamento</span>';
        const durationStr = o.duration_seconds ? formatDuration(o.duration_seconds) : "-";
        
        rowsHtml += `
            <tr>
                <td>${startStr}</td>
                <td>${endStr}</td>
                <td class="text-danger font-bold">${durationStr}</td>
            </tr>
        `;
    });
    tableBody.innerHTML = rowsHtml;
}

// ==========================================
// Geração dos Gráficos com Chart.js
// ==========================================

function renderSpeedChart(tests) {
    const ctx = document.getElementById("speedChart").getContext("2d");
    
    // Inverter array para exibir cronologicamente da esquerda para a direita
    const chronologicalTests = [...tests].reverse();
    
    const labels = chronologicalTests.map(t => formatIsoTime(t.timestamp, true));
    const downloads = chronologicalTests.map(t => t.download_mbps);
    const uploads = chronologicalTests.map(t => t.upload_mbps);
    
    // Linha horizontal de velocidade contratada
    const referenceLine = Array(chronologicalTests.length).fill(currentSettings.contracted_speed);

    if (speedChart) {
        speedChart.destroy();
    }

    // Criar gradiente para área de download
    const downGradient = ctx.createLinearGradient(0, 0, 0, 300);
    downGradient.addColorStop(0, "rgba(59, 130, 246, 0.3)");
    downGradient.addColorStop(1, "rgba(59, 130, 246, 0.0)");

    speedChart = new Chart(ctx, {
        type: 'line',
        data: {
            labels: labels,
            datasets: [
                {
                    label: 'Download (Mbps)',
                    data: downloads,
                    borderColor: '#3b82f6',
                    backgroundColor: downGradient,
                    fill: true,
                    tension: 0.3,
                    borderWidth: 3
                },
                {
                    label: 'Upload (Mbps)',
                    data: uploads,
                    borderColor: '#a855f7',
                    fill: false,
                    tension: 0.3,
                    borderWidth: 2
                },
                {
                    label: 'Contratado (Ref)',
                    data: referenceLine,
                    borderColor: '#ef4444',
                    borderDash: [5, 5],
                    fill: false,
                    pointStyle: 'none',
                    pointRadius: 0,
                    tension: 0,
                    borderWidth: 1.5
                }
            ]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: {
                legend: {
                    labels: { color: '#f3f4f6', font: { family: 'Inter' } }
                }
            },
            scales: {
                x: {
                    grid: { color: 'rgba(255, 255, 255, 0.05)' },
                    ticks: { color: '#9ca3af' }
                },
                y: {
                    grid: { color: 'rgba(255, 255, 255, 0.05)' },
                    ticks: { color: '#9ca3af' },
                    title: { display: true, text: 'Mbps', color: '#9ca3af' }
                }
            }
        }
    });
}

function renderLatencyChart(pingHistory) {
    const ctx = document.getElementById("latencyChart").getContext("2d");
    
    const labels = pingHistory.map(p => formatIsoTime(p.timestamp, true));
    const latencies = pingHistory.map(p => p.latency_ms);
    const losses = pingHistory.map(p => p.packet_loss_pct);

    if (latencyChart) {
        latencyChart.destroy();
    }

    latencyChart = new Chart(ctx, {
        type: 'line',
        data: {
            labels: labels,
            datasets: [
                {
                    label: 'Latência Média (ms)',
                    data: latencies,
                    borderColor: '#14b8a6',
                    backgroundColor: 'rgba(20, 184, 166, 0.1)',
                    yAxisID: 'y-latency',
                    tension: 0.3,
                    borderWidth: 2
                },
                {
                    label: 'Perda de Pacotes (%)',
                    data: losses,
                    borderColor: '#ef4444',
                    backgroundColor: 'rgba(239, 68, 68, 0.2)',
                    yAxisID: 'y-loss',
                    type: 'bar',
                    barThickness: 4
                }
            ]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            plugins: {
                legend: {
                    labels: { color: '#f3f4f6', font: { family: 'Inter' } }
                }
            },
            scales: {
                x: {
                    grid: { color: 'rgba(255, 255, 255, 0.05)' },
                    ticks: { color: '#9ca3af' }
                },
                'y-latency': {
                    position: 'left',
                    grid: { color: 'rgba(255, 255, 255, 0.05)' },
                    ticks: { color: '#9ca3af' },
                    title: { display: true, text: 'ms', color: '#9ca3af' }
                },
                'y-loss': {
                    position: 'right',
                    grid: { drawOnChartArea: false },
                    ticks: { color: '#9ca3af' },
                    min: 0,
                    max: 100,
                    title: { display: true, text: 'Perda %', color: '#9ca3af' }
                }
            }
        }
    });
}

// ==========================================
// Lógica de Eventos e Modais
// ==========================================

function setupEventListeners() {
    // Modal de Configurações
    const modal = document.getElementById("settings-modal");
    const btnSettings = document.getElementById("btn-settings");
    const btnCloseSettings = document.getElementById("btn-close-settings");
    const btnCancelSettings = document.getElementById("btn-cancel-settings");
    const settingsForm = document.getElementById("settings-form");

    btnSettings.addEventListener("click", () => {
        modal.classList.remove("hidden");
    });

    const closeModal = () => {
        modal.classList.add("hidden");
    };

    btnCloseSettings.addEventListener("click", closeModal);
    btnCancelSettings.addEventListener("click", closeModal);
    
    // Submissão das Configurações
    settingsForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        
        const payload = {
            contracted_speed: parseFloat(document.getElementById("input-contracted").value),
            speedtest_interval_minutes: parseInt(document.getElementById("input-speedtest-interval").value),
            ping_target: document.getElementById("input-ping-target").value,
            ping_interval_seconds: parseInt(document.getElementById("input-ping-interval").value)
        };

        try {
            const response = await fetch("/api/settings", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(payload)
            });

            if (response.ok) {
                closeModal();
                initApp(); // Recarregar tudo
            } else {
                alert("Erro ao salvar configurações.");
            }
        } catch (error) {
            console.error("Erro ao enviar configurações:", error);
            alert("Erro de conexão com o servidor.");
        }
    });

    // Testar Agora
    const btnTest = document.getElementById("btn-test-now");
    const loader = btnTest.querySelector(".btn-loader");
    const btnText = btnTest.querySelector(".btn-text");

    btnTest.addEventListener("click", async () => {
        // Desabilitar e exibir loader
        btnTest.disabled = true;
        loader.classList.remove("hidden");
        btnText.innerText = "Testando conexão...";

        try {
            const response = await fetch("/api/test-now", { 
                method: "POST",
                headers: { "Accept": "application/json" }
            });
            if (response.ok) {
                const result = await response.json();
                // Exibir pop-up informativo
                alert(`Teste concluído!\nServidor: ${result.server_name}\nDownload: ${result.download_mbps.toFixed(1)} Mbps\nUpload: ${result.upload_mbps.toFixed(1)} Mbps\nPing: ${result.ping_ms.toFixed(1)} ms\nPerda: ${result.packet_loss ? result.packet_loss.toFixed(1) : 0}%`);
                // Atualizar dados
                await updateDashboardMetrics();
            } else {
                alert("O teste de velocidade falhou.");
            }
        } catch (error) {
            console.error("Erro no teste manual:", error);
            alert("Erro de rede ao solicitar teste.");
        } finally {
            // Reabilitar e redefinir botão
            btnTest.disabled = false;
            loader.classList.add("hidden");
            btnText.innerText = "Testar Velocidade Agora";
        }
    });

    // Exportar Relatório de Reclamação
    const btnPrint = document.getElementById("btn-print");
    btnPrint.addEventListener("click", async () => {
        await preparePrintTables();
        window.print();
    });
}

// Prepara as tabelas de impressão com dados consolidados antes do print do navegador
async function preparePrintTables() {
    document.getElementById("print-date").innerText = new Date().toLocaleString("pt-BR");

    try {
        // Histórico recente para a tabela de testes de velocidade da impressão
        const historyRes = await fetch("/api/history");
        const outagesRes = await fetch("/api/outages");
        
        if (historyRes.ok) {
            const historyData = await historyRes.json();
            const printSpeedBody = document.querySelector("#print-speed-table tbody");
            
            if (historyData.speed_tests.length === 0) {
                printSpeedBody.innerHTML = `<tr><td colspan="6" style="text-align:center">Nenhum teste de velocidade registrado.</td></tr>`;
            } else {
                let html = "";
                // Pegar os testes das últimas 24h
                historyData.speed_tests.forEach(t => {
                    const dt = new Date(t.timestamp).toLocaleString("pt-BR");
                    html += `
                        <tr>
                            <td>${dt}</td>
                            <td>${t.download_mbps.toFixed(1)} Mbps</td>
                            <td>${t.upload_mbps.toFixed(1)} Mbps</td>
                            <td>${t.ping_ms.toFixed(1)} ms</td>
                            <td>${t.packet_loss ? t.packet_loss.toFixed(1) : 0}%</td>
                            <td>${t.server_name || "-"}</td>
                        </tr>
                    `;
                });
                printSpeedBody.innerHTML = html;
            }
        }

        if (outagesRes.ok) {
            const outagesData = await outagesRes.json();
            const printOutagesBody = document.querySelector("#print-outages-table tbody");
            
            if (outagesData.length === 0) {
                printOutagesBody.innerHTML = `<tr><td colspan="3" style="text-align:center">Nenhuma queda de conexão registrada.</td></tr>`;
            } else {
                let html = "";
                outagesData.forEach(o => {
                    const startStr = new Date(o.start_time).toLocaleString("pt-BR");
                    const endStr = o.end_time ? new Date(o.end_time).toLocaleString("pt-BR") : "Em andamento";
                    const durationStr = o.duration_seconds ? formatDuration(o.duration_seconds) : "-";
                    
                    html += `
                        <tr>
                            <td>${startStr}</td>
                            <td>${endStr}</td>
                            <td>${durationStr}</td>
                        </tr>
                    `;
                });
                printOutagesBody.innerHTML = html;
            }
        }
    } catch (e) {
        console.error("Erro ao preparar dados de impressão:", e);
    }
}

// ==========================================
// Funções Utilitárias de Formatação
// ==========================================

function formatIsoTime(isoString, timeOnly = false) {
    try {
        const date = new Date(isoString);
        if (isNaN(date.getTime())) return isoString;
        
        if (timeOnly) {
            return date.toLocaleTimeString("pt-BR", { hour: '2-digit', minute: '2-digit' });
        }
        
        return date.toLocaleString("pt-BR", {
            day: '2-digit',
            month: '2-digit',
            hour: '2-digit',
            minute: '2-digit',
            second: '2-digit'
        });
    } catch (e) {
        return isoString;
    }
}

function formatDuration(seconds) {
    if (!seconds) return "-";
    if (seconds < 60) {
        return `${Math.round(seconds)}s`;
    }
    const mins = Math.floor(seconds / 60);
    const secs = Math.round(seconds % 60);
    if (mins < 60) {
        return `${mins}m ${secs}s`;
    }
    const hrs = Math.floor(mins / 60);
    const remMins = mins % 60;
    return `${hrs}h ${remMins}m`;
}
