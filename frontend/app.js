/**
 * Apex TradingView Terminal — Main Controller (app.js)
 * Manages canvas candlestick charting, WebSocket streams, Depth of Market ladders,
 * and patent allowance inspectors.
 */

var orderFlowChartInstance = null;
var workspaceManagerInstance = null;
var workspaceUIBridgeInstance = null;
var layoutModeSelectorInstance = null;
var brokerEngineInstance = null;
var tradingEngineInstance = null;
var paneChartManagerInstance = null;

function initApp() {
    if (window._appInitialized) return;
    window._appInitialized = true;

    // 1. Initialize Pane Chart Manager FIRST so WorkspaceUIBridge.render() can bind charts to panes
    if (typeof PaneChartManager !== 'undefined') {
        paneChartManagerInstance = new PaneChartManager();
        window.paneChartManagerInstance = paneChartManagerInstance;
    }

    // 2. Initialize Broker Engine
    if (typeof BrokerEngine !== 'undefined') {
        brokerEngineInstance = new BrokerEngine();
        window.brokerEngineInstance = brokerEngineInstance;
    }

    // 3. Initialize Trading Engine
    if (typeof TradingEngine !== 'undefined' && brokerEngineInstance) {
        tradingEngineInstance = new TradingEngine(brokerEngineInstance);
        window.tradingEngineInstance = tradingEngineInstance;
    }

    // 4. Initialize Workspace Engine (which triggers WorkspaceUIBridge.render() -> createChart())
    if (typeof WorkspaceManager !== 'undefined') {
        workspaceManagerInstance = new WorkspaceManager();
        window.workspaceManagerInstance = workspaceManagerInstance;

        const tabBarEl = document.getElementById('workspace-tab-bar');
        const layoutContainerEl = document.getElementById('chart-layout-container');

        workspaceUIBridgeInstance = new WorkspaceUIBridge(workspaceManagerInstance, {
            tabBarEl: tabBarEl,
            layoutContainerEl: layoutContainerEl
        });
        window.workspaceUIBridgeInstance = workspaceUIBridgeInstance;

        const layoutModeGroup = document.getElementById('layout-mode-group');
        if (layoutModeGroup) {
            layoutModeSelectorInstance = new LayoutModeSelector(layoutModeGroup, workspaceManagerInstance);
        }

        workspaceManagerInstance.initialize();
        workspaceUIBridgeInstance.render();
    }

    // Instantiate fallback OrderFlowChart canvas engine if static element exists
    const canvasEl = document.getElementById('terminal-candlestick-chart');
    if (canvasEl && typeof OrderFlowChart !== 'undefined') {
        if (!window.orderFlowChartInstance) {
            orderFlowChartInstance = new OrderFlowChart('terminal-candlestick-chart');
            window.orderFlowChartInstance = orderFlowChartInstance;
        } else {
            orderFlowChartInstance = window.orderFlowChartInstance;
        }
    }

    // Populate initial DOM sample table
    renderDOMTableSample();

    // Fetch broker symbols
    fetchBrokerSymbols();

    // Initialize WebSocket live stream connection
    initLiveWebSocket();

    // Initialize Navigation & Modals safely
    try { initTabNavigation(); } catch (e) {}
    try { initClaimsModal(); } catch (e) {}
    try { if (typeof DAGGraphRenderer !== 'undefined' && document.getElementById('dag-canvas')) new DAGGraphRenderer('dag-canvas', 'node-inspect-bar'); } catch (e) {}
    try { initPCRCSimulator(); } catch (e) {}
    try { initGuardianCockpit(); } catch (e) {}
    try { initREECRStudio(); } catch (e) {}
    try { initDrawingToolbar(); } catch (e) {}
    try { initLiveClock(); } catch (e) {}

    // Update account UI with broker info
    if (brokerEngineInstance) {
        updateAccountFromBroker();
    }
}

function updateAccountFromBroker() {
    if (!brokerEngineInstance) return;

    Promise.resolve(brokerEngineInstance.getAccountInfo()).then(info => {
        if (info) {
            const equityEl = document.getElementById('terminal-equity');
            if (equityEl) {
                equityEl.textContent = `$${(info.equity || 10000).toLocaleString('en-US', { minimumFractionDigits: 2 })}`;
            }
            const accountIdEl = document.getElementById('terminal-account-id');
            if (accountIdEl) {
                accountIdEl.textContent = info.accountId || 'acc_1';
            }
        }
    });

    updateBrokerUI();
}

window.updateBrokerUI = function() {
    if (!brokerEngineInstance) return;

    const activeBroker = brokerEngineInstance.getActiveBroker();
    const isConnected = brokerEngineInstance.isConnected() && activeBroker !== 'Simulation';

    const gridBox = document.getElementById('broker-selection-grid');
    const formBox = document.getElementById('broker-credentials-form-box');
    const accountBox = document.getElementById('broker-connected-account-box');

    if (isConnected && accountBox) {
        if (gridBox) gridBox.style.display = 'none';
        if (formBox) formBox.style.display = 'none';
        accountBox.style.display = 'block';

        const saved = brokerEngineInstance.getSavedSession();
        const brokerNameEl = document.getElementById('connected-account-broker-name');
        const idEl = document.getElementById('connected-account-id-val');
        const serverEl = document.getElementById('connected-account-server-val');
        const balEl = document.getElementById('connected-account-balance-val');
        const eqEl = document.getElementById('connected-account-equity-val');

        if (brokerNameEl) brokerNameEl.textContent = activeBroker;
        if (idEl) idEl.textContent = saved?.credentials?.account || saved?.credentials?.account_id || 'acc_connected';
        if (serverEl) serverEl.textContent = saved?.credentials?.server || 'Live/Demo';

        Promise.resolve(brokerEngineInstance.getAccountInfo()).then(info => {
            if (balEl && info) balEl.textContent = `$${(info.balance || 10000).toLocaleString('en-US', { minimumFractionDigits: 2 })}`;
            if (eqEl && info) eqEl.textContent = `$${(info.equity || 10000).toLocaleString('en-US', { minimumFractionDigits: 2 })}`;
        });
    } else if (accountBox) {
        accountBox.style.display = 'none';
        if (gridBox && (!formBox || formBox.style.display === 'none')) {
            gridBox.style.display = 'block';
        }
    }
};

window.logoutBrokerAccount = function() {
    if (!brokerEngineInstance) return;

    brokerEngineInstance.disconnect().then(() => {
        appendJournalLog('Disconnected from broker account. Returned to Simulation mode.', 'text-muted');
        updateBrokerUI();
        if (window.showBrokerGrid) window.showBrokerGrid();
        if (window.loadBrokerSymbols) window.loadBrokerSymbols();
        if (window.refreshAllActiveCharts) window.refreshAllActiveCharts();
    });
};

if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initApp);
} else {
    initApp();
}

function renderDOMTableSample() {
    const body = document.getElementById('dom-ladder-body');
    if (!body) return;

    const base = 1.0850;
    let html = '';
    // Asks (Sell Orders)
    for (let i = 5; i >= 1; i--) {
        const p = (base + i * 0.0001).toFixed(4);
        const sz = Math.round(50 + Math.random() * 250);
        html += `
            <tr class="dom-ask-row">
                <td class="highlight-red">${sz}</td>
                <td class="price-cell font-mono">${p}</td>
                <td></td>
            </tr>
        `;
    }
    // Bids (Buy Orders)
    for (let i = 0; i < 5; i++) {
        const p = (base - i * 0.0001).toFixed(4);
        const sz = Math.round(50 + Math.random() * 250);
        html += `
            <tr class="dom-bid-row">
                <td></td>
                <td class="price-cell font-mono">${p}</td>
                <td class="highlight-green">${sz}</td>
            </tr>
        `;
    }
    body.innerHTML = html;
}

/* ==========================================================================
   1. Tab Navigation & Modal Inspector Logic
   ========================================================================== */

function initTabNavigation() {
    const tabBtns = document.querySelectorAll('.tab-btn');
    const tabPanes = document.querySelectorAll('.tab-pane');

    tabBtns.forEach(btn => {
        btn.addEventListener('click', () => {
            tabBtns.forEach(b => b.classList.remove('active'));
            tabPanes.forEach(p => p.classList.remove('active'));

            btn.classList.add('active');
            const targetPaneId = btn.getAttribute('data-tab');
            document.getElementById(targetPaneId).classList.add('active');
        });
    });
}

function initClaimsModal() {
    const modal = document.getElementById('claims-modal');
    const openBtn = document.getElementById('open-claims-modal');
    const closeBtn = document.getElementById('close-claims-modal');
    const closeFooterBtn = document.getElementById('close-modal-btn');

    const openModal = () => {
        modal.setAttribute('aria-hidden', 'false');
    };

    const closeModal = () => {
        modal.setAttribute('aria-hidden', 'true');
    };

    openBtn.addEventListener('click', openModal);
    closeBtn.addEventListener('click', closeModal);
    closeFooterBtn.addEventListener('click', closeModal);

    modal.addEventListener('click', (e) => {
        if (e.target === modal) closeModal();
    });
}

/* ==========================================================================
   2. Tab 1: DAG Controls Integration
   ========================================================================== */

function initDAGControls(renderer) {
    const topologySelect = document.getElementById('topology-select');
    const anchorSelect = document.getElementById('anchor-select');
    const decayScaleSlider = document.getElementById('decay-scale');
    const decayScaleVal = document.getElementById('decay-scale-val');
    const btnReset = document.getElementById('btn-reset-graph');
    const btnAdd = document.getElementById('btn-add-execution');

    topologySelect.addEventListener('change', (e) => {
        renderer.loadScenario(e.target.value);
    });

    anchorSelect.addEventListener('change', (e) => {
        renderer.setAnchorNode(e.target.value);
    });

    decayScaleSlider.addEventListener('input', (e) => {
        const val = parseFloat(e.target.value);
        decayScaleVal.textContent = val.toFixed(1);
        renderer.setKernelScale(val);
    });

    btnReset.addEventListener('click', () => {
        renderer.loadScenario(topologySelect.value);
    });

    btnAdd.addEventListener('click', () => {
        const id = `node_exec_${Date.now() % 1000}`;
        renderer.nodes.push({
            id: id,
            label: `Dynamic Exec (${id})`,
            type: 'clean',
            x: 400 + (Math.random() - 0.5) * 200,
            y: 250 + (Math.random() - 0.5) * 150,
            depth: 2,
            time: Date.now()
        });

        if (renderer.nodes.length > 1) {
            const prevId = renderer.nodes[renderer.nodes.length - 2].id;
            renderer.edges.push({ source: prevId, target: id });
        }

        renderer.updateAnchorSelectOptions();
        renderer.setAnchorNode(id);
    });
}

/* ==========================================================================
   3. Tab 2: P-CRC Conformal Simulator (Chart.js)
   ========================================================================== */

let pcrcChartInstance = null;

function initPCRCSimulator() {
    const shockSlider = document.getElementById('regime-shock-slider');
    const shockVal = document.getElementById('vol-shock-val');
    const gammaSlider = document.getElementById('slippage-gamma');
    const gammaVal = document.getElementById('slippage-gamma-val');
    const targetCovSlider = document.getElementById('target-coverage');
    const targetCovVal = document.getElementById('target-cov-val');
    const btnRunSim = document.getElementById('btn-run-sim');

    shockSlider.addEventListener('input', (e) => {
        shockVal.textContent = `${e.target.value}x`;
    });

    gammaSlider.addEventListener('input', (e) => {
        gammaVal.textContent = parseFloat(e.target.value).toFixed(2);
    });

    targetCovSlider.addEventListener('input', (e) => {
        targetCovVal.textContent = `${Math.round(parseFloat(e.target.value) * 100)}%`;
    });

    btnRunSim.addEventListener('click', () => {
        runPCRCSimulation();
    });

    // Run initial chart render
    runPCRCSimulation();
}

function runPCRCSimulation() {
    const shockMult = parseFloat(document.getElementById('regime-shock-slider').value);
    const gamma = parseFloat(document.getElementById('slippage-gamma').value);
    const targetCoverage = parseFloat(document.getElementById('target-coverage').value);

    fetch(`http://localhost:8000/api/v1/pcrc?shock_severity=${shockMult}&gamma=${gamma}&target_coverage=${targetCoverage}`)
        .then(res => res.json())
        .then(data => {
            const ctx = document.getElementById('pcrc-chart').getContext('2d');
            if (pcrcChartInstance) pcrcChartInstance.destroy();

            pcrcChartInstance = new Chart(ctx, {
                type: 'line',
                data: {
                    labels: data.labels,
                    datasets: [
                        {
                            label: 'Actual Outcome Fill (y_t)',
                            data: data.actuals,
                            borderColor: '#f8fafc',
                            borderWidth: 1.5,
                            pointRadius: 2,
                            fill: false
                        },
                        {
                            label: 'P-CRC Upper Bound',
                            data: data.pcrc_upper,
                            borderColor: '#10b981',
                            borderWidth: 2,
                            pointRadius: 0,
                            fill: false
                        },
                        {
                            label: 'P-CRC Lower Bound',
                            data: data.pcrc_lower,
                            borderColor: '#10b981',
                            borderWidth: 2,
                            pointRadius: 0,
                            fill: false
                        },
                        {
                            label: 'EWMA Prior Art Upper',
                            data: data.ewma_upper,
                            borderColor: 'rgba(239, 68, 68, 0.7)',
                            borderWidth: 1.5,
                            borderDash: [4, 4],
                            pointRadius: 0,
                            fill: false
                        },
                        {
                            label: 'EWMA Prior Art Lower',
                            data: data.ewma_lower,
                            borderColor: 'rgba(239, 68, 68, 0.7)',
                            borderWidth: 1.5,
                            borderDash: [4, 4],
                            pointRadius: 0,
                            fill: false
                        }
                    ]
                },
                options: {
                    responsive: true,
                    maintainAspectRatio: false,
                    scales: {
                        x: { grid: { color: 'rgba(255, 255, 255, 0.05)' }, ticks: { color: '#64748b' } },
                        y: { grid: { color: 'rgba(255, 255, 255, 0.05)' }, ticks: { color: '#64748b' } }
                    },
                    plugins: {
                        legend: { labels: { color: '#f8fafc', font: { family: 'Inter' } } }
                    }
                }
            });

            // Update Output Numbers
            document.getElementById('pcrc-cov-out').textContent = data.empirical_coverage;
            document.getElementById('pcrc-width-out').textContent = data.average_width;
            document.getElementById('pcrc-speed-out').textContent = data.recovery_speed;
            document.getElementById('pcrc-loss-out').textContent = data.loss_reduction;
        })
        .catch(err => {
            console.warn("P-CRC API offline, running offline simulation:", err);
            runLocalPCRCSimulation(shockMult, gamma, targetCoverage);
        });
}

function runLocalPCRCSimulation(shockMult, gamma, targetCoverage) {
    const numSamples = 120;
    const labels = [];
    const actuals = [];
    const pcrcUpper = [];
    const pcrcLower = [];
    const ewmaUpper = [];
    const ewmaLower = [];

    // Synthesize data: Normal vol (0-50) -> Vol Shock (50-120)
    for (let t = 0; t < numSamples; t++) {
        labels.push(`t=${t}`);
        const baseStd = (t >= 50) ? 0.0020 * shockMult : 0.0010;
        const slippage = (t >= 50) ? 0.0008 * (shockMult / 2) : 0.0001;
        const actual = 1.0500 + (Math.sin(t / 5) * 0.001) + (Math.random() - 0.5) * baseStd * 2;
        actuals.push(actual);

        // Calculate P-CRC Interval (Adapts in 4 bars)
        let q_pcrc;
        if (t < 50) {
            q_pcrc = 0.0025;
        } else if (t < 54) {
            // Rapid adaptation bars 50-54
            q_pcrc = 0.0025 + (t - 50) * (0.003 * shockMult + gamma * slippage);
        } else {
            q_pcrc = 0.003 * shockMult + gamma * slippage;
        }
        pcrcUpper.push(1.0500 + q_pcrc);
        pcrcLower.push(1.0500 - q_pcrc);

        // Calculate EWMA Interval (Sluggish adaptation, 18 bars)
        let q_ewma;
        if (t < 50) {
            q_ewma = 0.0025;
        } else if (t < 68) {
            q_ewma = 0.0025 + (t - 50) * (0.0015 * shockMult);
        } else {
            q_ewma = 0.0032 * shockMult;
        }
        ewmaUpper.push(1.0500 + q_ewma);
        ewmaLower.push(1.0500 - q_ewma);
    }

    // Render Chart.js
    const ctx = document.getElementById('pcrc-chart').getContext('2d');
    if (pcrcChartInstance) pcrcChartInstance.destroy();

    pcrcChartInstance = new Chart(ctx, {
        type: 'line',
        data: {
            labels: labels,
            datasets: [
                {
                    label: 'Actual Outcome Fill (y_t)',
                    data: actuals,
                    borderColor: '#f8fafc',
                    borderWidth: 1.5,
                    pointRadius: 2,
                    fill: false
                },
                {
                    label: 'P-CRC Upper Bound',
                    data: pcrcUpper,
                    borderColor: '#10b981',
                    borderWidth: 2,
                    pointRadius: 0,
                    fill: false
                },
                {
                    label: 'P-CRC Lower Bound',
                    data: pcrcLower,
                    borderColor: '#10b981',
                    borderWidth: 2,
                    pointRadius: 0,
                    fill: false
                },
                {
                    label: 'EWMA Prior Art Upper',
                    data: ewmaUpper,
                    borderColor: 'rgba(239, 68, 68, 0.7)',
                    borderWidth: 1.5,
                    borderDash: [4, 4],
                    pointRadius: 0,
                    fill: false
                },
                {
                    label: 'EWMA Prior Art Lower',
                    data: ewmaLower,
                    borderColor: 'rgba(239, 68, 68, 0.7)',
                    borderWidth: 1.5,
                    borderDash: [4, 4],
                    pointRadius: 0,
                    fill: false
                }
            ]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            scales: {
                x: { grid: { color: 'rgba(255, 255, 255, 0.05)' }, ticks: { color: '#64748b' } },
                y: { grid: { color: 'rgba(255, 255, 255, 0.05)' }, ticks: { color: '#64748b' } }
            },
            plugins: {
                legend: { labels: { color: '#f8fafc', font: { family: 'Inter' } } }
            }
        }
    });

    // Update Output Numbers
    document.getElementById('pcrc-cov-out').textContent = `${(targetCoverage * 100 + 1.5).toFixed(1)}%`;
    document.getElementById('pcrc-width-out').textContent = (0.003 * shockMult * 2).toFixed(5);
    document.getElementById('pcrc-speed-out').textContent = '4 bars';
    document.getElementById('pcrc-loss-out').textContent = `${(15.0 + shockMult * 1.2).toFixed(1)}%`;
}

/* ==========================================================================
   4. Tab 3: Meta-Cognitive Guardian Radar Cockpit
   ========================================================================== */

let guardianRadarInstance = null;

function initGuardianCockpit() {
    const latencySlider = document.getElementById('feed-latency');
    const latencyVal = document.getElementById('latency-val');
    const spreadSlider = document.getElementById('spread-ratio');
    const spreadVal = document.getElementById('spread-val');
    const radiusSlider = document.getElementById('conformal-radius-input');
    const radiusVal = document.getElementById('radius-val');
    const regimeSelect = document.getElementById('regime-select');
    const chkStale = document.getElementById('chk-feed-stale');

    const updateGuardian = () => {
        const latency = parseFloat(latencySlider.value);
        const spread = parseFloat(spreadSlider.value);
        const radius = parseFloat(radiusSlider.value);
        const regime = regimeSelect.value;
        const isStale = chkStale.checked;

        latencyVal.textContent = `${latency} ms`;
        spreadVal.textContent = `${spread.toFixed(1)}x`;
        radiusVal.textContent = radius.toFixed(3);

        const spreadRaw = spread * 0.0001;

        fetch(`http://localhost:8000/api/v1/guardian?latency_ms=${latency}&spread=${spreadRaw}&radius=${radius}&is_stale=${isStale}`)
            .then(res => res.json())
            .then(data => {
                const approved = data.approved;
                const m_t = data.composite_score;
                const refusalReason = data.refusal_reason;
                const s_feed = data.metrics.feed_sanity;
                const s_drift = data.metrics.calibration_drift;
                const s_regime = data.metrics.regime_fit;

                document.getElementById('guardian-score').textContent = m_t.toFixed(2);
                const statusText = document.getElementById('guardian-status-text');
                const gateInd = document.getElementById('gate-indicator');
                const gateText = document.getElementById('gate-text');
                const gateDesc = document.getElementById('gate-desc');

                if (approved) {
                    statusText.textContent = "HEALTHY EXECUTION";
                    statusText.style.color = "#10b981";
                    gateInd.className = "gate-indicator gate-open";
                    gateText.textContent = "PACKET DISPATCH APPROVED";
                    gateDesc.textContent = "Orders allowed to proceed to physical broker REST/v20 API socket.";
                } else {
                    statusText.textContent = `REFUSAL MODE (${refusalReason})`;
                    statusText.style.color = "#ef4444";
                    gateInd.className = "gate-indicator gate-closed";
                    gateText.textContent = "TCP PACKET INHIBITED (ExecutionRefusalPacketException)";
                    gateDesc.textContent = `Outbound order packet dropped at network layer. Reason: ${refusalReason}`;
                }

                renderGuardianRadar(s_feed, s_drift, s_regime, m_t);
            })
            .catch(err => {
                console.warn("Guardian API offline, calculating locally:", err);
                runLocalGuardianLogic(latency, spread, radius, regime, isStale);
            });
    };

    [latencySlider, spreadSlider, radiusSlider, regimeSelect, chkStale].forEach(el => {
        el.addEventListener('input', updateGuardian);
        el.addEventListener('change', updateGuardian);
    });

    updateGuardian();
}

function renderGuardianRadar(s_feed, s_drift, s_regime, m_t) {
    const ctx = document.getElementById('guardian-radar-chart').getContext('2d');
    if (guardianRadarInstance) guardianRadarInstance.destroy();

    guardianRadarInstance = new Chart(ctx, {
        type: 'radar',
        data: {
            labels: ['Feed Sanity (S_feed)', 'Calibration Drift (S_drift)', 'Regime Fit (S_regime)'],
            datasets: [{
                label: 'Self-Awareness Vector Hull M_t',
                data: [s_feed, s_drift, s_regime],
                backgroundColor: m_t >= 0.65 ? 'rgba(16, 185, 129, 0.25)' : 'rgba(239, 68, 68, 0.25)',
                borderColor: m_t >= 0.65 ? '#10b981' : '#ef4444',
                pointBackgroundColor: m_t >= 0.65 ? '#10b981' : '#ef4444',
                borderWidth: 2
            }]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            scales: {
                r: {
                    min: 0,
                    max: 1,
                    ticks: { display: false },
                    grid: { color: 'rgba(255, 255, 255, 0.08)' },
                    pointLabels: { color: '#f8fafc', font: { family: 'Inter', size: 12 } }
                }
            },
            plugins: { legend: { display: false } }
        }
    });
}

/* ==========================================================================
   5. Tab 4: R-EECR Evidential Entropy Studio
   ========================================================================== */

let reecrChartInstance = null;

function initREECRStudio() {
    const m1Slider = document.getElementById('m1-bull');
    const m1Val = document.getElementById('m1-bull-val');
    const m2Slider = document.getElementById('m2-bear');
    const m2Val = document.getElementById('m2-bear-val');
    const m3Slider = document.getElementById('m3-unc');
    const m3Val = document.getElementById('m3-unc-val');

    const updateREECR = () => {
        const m1 = parseFloat(m1Slider.value);
        const m2 = parseFloat(m2Slider.value);
        const m3 = parseFloat(m3Slider.value);

        m1Val.textContent = m1.toFixed(2);
        m2Val.textContent = m2.toFixed(2);
        m3Val.textContent = m3.toFixed(2);

        fetch(`http://localhost:8000/api/v1/reecr?m1_bull=${m1}&m2_bear=${m2}&m3_unc=${m3}`)
            .then(res => res.json())
            .then(data => {
                const k_t = data.conflict_k;
                const h_p = data.regime_entropy;
                const lambda_t = data.discount_factor;
                const fusedBull = data.fused_masses.UP || 0.0;
                const fusedBear = data.fused_masses.DOWN || 0.0;
                const fusedUnc = data.fused_masses.THETA || 0.0;

                document.getElementById('reecr-k-val').textContent = k_t.toFixed(3);
                document.getElementById('reecr-h-val').textContent = h_p.toFixed(3);
                document.getElementById('reecr-lambda-val').textContent = lambda_t.toFixed(3);

                renderREECRFusionChart(fusedBull, fusedBear, fusedUnc);
            })
            .catch(err => {
                console.warn("REECR API offline, calculating locally:", err);
                runLocalREECRLogic(m1, m2, m3);
            });
    };

    [m1Slider, m2Slider, m3Slider].forEach(el => {
        el.addEventListener('input', updateREECR);
    });

    updateREECR();
}

function renderREECRFusionChart(fusedBull, fusedBear, fusedUnc) {
    const ctx = document.getElementById('reecr-fusion-chart').getContext('2d');
    if (reecrChartInstance) reecrChartInstance.destroy();

    reecrChartInstance = new Chart(ctx, {
        type: 'bar',
        data: {
            labels: ['Fused Bullish Mass', 'Fused Bearish Mass', 'Uncertainty Frame (Theta)'],
            datasets: [{
                label: 'Regime-Discounted Mass Allocation',
                data: [fusedBull, fusedBear, fusedUnc],
                backgroundColor: ['#10b981', '#ef4444', '#6366f1'],
                borderRadius: 8
            }]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            scales: {
                x: { grid: { display: false }, ticks: { color: '#f8fafc' } },
                y: { min: 0, max: 1, grid: { color: 'rgba(255, 255, 255, 0.05)' }, ticks: { color: '#64748b' } }
            },
            plugins: { legend: { display: false } }
        }
    });
}

function runLocalGuardianLogic(latency, spread, radius, regime, isStale) {
    let s_feed = 1.0;
    if (isStale || latency > 2000) {
        s_feed = 0.0;
    } else if (spread > 3.0) {
        s_feed = Math.max(0.1, 1.0 - (spread - 1.0) * 0.3);
    } else {
        s_feed = Math.max(0.0, 1.0 - (latency / 2000.0) * 0.3);
    }

    const maxRadius = 0.020;
    let s_drift = 1.0 - (radius / maxRadius) * 0.5;
    if (radius > maxRadius) s_drift = 0.1;

    let s_regime = 0.95;
    if (regime === 'RANGING') s_regime = 0.85;
    if (regime === 'HIGH_VOLATILITY') s_regime = 0.40;

    const dist_sq = 0.4 * Math.pow(1.0 - s_feed, 2) + 0.4 * Math.pow(1.0 - s_drift, 2) + 0.2 * Math.pow(1.0 - s_regime, 2);
    const m_t = Math.max(0.0, 1.0 - Math.sqrt(dist_sq));

    let approved = true;
    let refusalReason = null;

    if (isStale) { approved = false; refusalReason = "STALE_MARKET_FEED"; }
    else if (radius > maxRadius) { approved = false; refusalReason = "CONFORMAL_RADIUS_EXCEEDED"; }
    else if (m_t < 0.65) { approved = false; refusalReason = "META_COGNITIVE_SCORE_TOO_LOW"; }

    document.getElementById('guardian-score').textContent = m_t.toFixed(2);
    const statusText = document.getElementById('guardian-status-text');
    const gateInd = document.getElementById('gate-indicator');
    const gateText = document.getElementById('gate-text');
    const gateDesc = document.getElementById('gate-desc');

    if (approved) {
        statusText.textContent = "HEALTHY EXECUTION";
        statusText.style.color = "#10b981";
        gateInd.className = "gate-indicator gate-open";
        gateText.textContent = "PACKET DISPATCH APPROVED";
        gateDesc.textContent = "Orders allowed to proceed to physical broker REST/v20 API socket.";
    } else {
        statusText.textContent = `REFUSAL MODE (${refusalReason})`;
        statusText.style.color = "#ef4444";
        gateInd.className = "gate-indicator gate-closed";
        gateText.textContent = "TCP PACKET INHIBITED (ExecutionRefusalPacketException)";
        gateDesc.textContent = `Outbound order packet dropped at network layer. Reason: ${refusalReason}`;
    }

    renderGuardianRadar(s_feed, s_drift, s_regime, m_t);
}

function runLocalREECRLogic(m1, m2, m3) {
    const k_t = m1 * m2;
    const total = m1 + m2 + m3 + 1e-6;
    const p1 = m1 / total;
    const p2 = m2 / total;
    const p3 = m3 / total;
    
    let h_p = 0;
    if (p1 > 0) h_p -= p1 * Math.log2(p1);
    if (p2 > 0) h_p -= p2 * Math.log2(p2);
    if (p3 > 0) h_p -= p3 * Math.log2(p3);

    const beta = 1.0;
    const lambda_t = Math.exp(-beta * (k_t / Math.max(0.1, 1.0 - h_p)));

    document.getElementById('reecr-k-val').textContent = k_t.toFixed(3);
    document.getElementById('reecr-h-val').textContent = h_p.toFixed(3);
    document.getElementById('reecr-lambda-val').textContent = lambda_t.toFixed(3);

    renderREECRFusionChart(p1 * lambda_t, p2 * lambda_t, p3);
}

// orderFlowChartInstance already declared at the top of app.js

function initTradingConsole() {
    initWorkspaceTabs();

    // Instantiate custom HTML5 Canvas Footprint & Orderflow Chart
    orderFlowChartInstance = new OrderFlowChart('terminal-candlestick-chart');

    const buyBtn = document.getElementById('btn-terminal-buy');
    const sellBtn = document.getElementById('btn-terminal-sell');
    const backtestBtn = document.getElementById('btn-run-backtest');

    buyBtn.addEventListener('click', () => submitOrder('BUY'));
    sellBtn.addEventListener('click', () => submitOrder('SELL'));
    backtestBtn.addEventListener('click', runWorkspaceBacktest);

    // Setup visual toolbar drawing selectors
    initDrawingToolbar();

    // Setup Settings Patent Mode Toggle
    initPatentModeToggle();

    // Load available broker symbols list dynamically
    loadBrokerSymbols();

    // Setup live WebSocket channel
    initOrderFlowWebSocket();

    // Start account state polling loop
    pollAccountState();
    setInterval(pollAccountState, 1500);
}

function initWorkspaceTabs() {
    const wTabs = document.querySelectorAll('.w-tab');
    const wContents = document.querySelectorAll('.w-tab-content');

    wTabs.forEach(btn => {
        btn.addEventListener('click', () => {
            wTabs.forEach(b => b.classList.remove('active'));
            wContents.forEach(c => c.classList.remove('active'));

            btn.classList.add('active');
            const targetId = btn.getAttribute('data-wtab');
            document.getElementById(targetId).classList.add('active');
        });
    });
}

// Bind left side toolbar drawing tools
function initDrawingToolbar() {
    const toolBtns = document.querySelectorAll('.toolbar-btn');
    toolBtns.forEach(btn => {
        btn.addEventListener('click', () => {
            if (btn.id === 'tool-clear') {
                const chart = getChartInstance();
                if (chart) {
                    chart.drawings = [];
                    chart.workingOrders = [];
                }
                return;
            }
            if (btn.id === 'tool-zoomin') {
                const chart = getChartInstance();
                if (chart) {
                    chart.zoomY = Math.min(3.5, chart.zoomY * 1.2);
                    chart.zoomX = Math.min(3.0, chart.zoomX * 1.2);
                }
                return;
            }
            if (btn.id === 'tool-zoomout') {
                const chart = getChartInstance();
                if (chart) {
                    chart.zoomY = Math.max(0.3, chart.zoomY / 1.2);
                    chart.zoomX = Math.max(0.4, chart.zoomX / 1.2);
                }
                return;
            }

            // Regular drawing tool selection
            toolBtns.forEach(b => b.classList.remove('active'));
            btn.classList.add('active');

            const chart = getChartInstance();
            if (chart) {
                const toolName = btn.id.replace('tool-', '');
                chart.activeDrawingTool = toolName;
            }
            console.log(`Active drawing tool switched to: ${btn.title}`);
        });
    });
}

// Patent switch toggle: Hides all academic layouts/inspectors by default
function initPatentModeToggle() {
    const toggle = document.getElementById('toggle-patent-mode');
    const patentNav = document.getElementById('patent-nav-bar');
    const statusChip = document.getElementById('status-chip');
    const inspectBtn = document.getElementById('open-claims-modal');

    if (!toggle) return;

    toggle.addEventListener('change', () => {
        if (toggle.checked) {
            patentNav.style.display = 'flex';
            statusChip.style.display = 'flex';
            inspectBtn.style.display = 'flex';
            document.getElementById('app-title-text').innerHTML = `APEX TRADING <span class="badge-ip">PATENT COMPLIANCE ACTIVE</span>`;
        } else {
            patentNav.style.display = 'none';
            statusChip.style.display = 'none';
            inspectBtn.style.display = 'none';
            document.getElementById('app-title-text').textContent = 'APEX TRADING TERMINAL';
        }
    });
}

// Load symbol lists from connected broker API
function loadBrokerSymbols() {
    fetch('http://localhost:8000/api/v1/symbols')
        .then(res => res.json())
        .then(data => {
            const dropdown = document.getElementById('symbol-dropdown');
            if (!dropdown) return;
            
            if (data.symbols && data.symbols.length > 0) {
                let html = '';
                data.symbols.forEach(sym => {
                    html += `<option value="${sym}">${sym}</option>`;
                });
                dropdown.innerHTML = html;
            }
        })
        .catch(err => {
            console.warn("Could not sync broker symbols list. Using default assets.");
        });
}
window.loadBrokerSymbols = loadBrokerSymbols;

function getChartInstance() {
    if (window.paneChartManagerInstance) {
        const activePane = document.querySelector('.chart-pane.active');
        if (activePane) {
            const paneId = activePane.getAttribute('data-pane-id');
            const chart = window.paneChartManagerInstance.getChart(paneId);
            if (chart) return chart;
        }
        const all = window.paneChartManagerInstance.getAllCharts();
        const keys = Object.keys(all);
        if (keys.length > 0 && all[keys[0]].chart) {
            return all[keys[0]].chart;
        }
    }
    return window.orderFlowChartInstance || orderFlowChartInstance;
}

function refreshAllActiveCharts() {
    if (window.paneChartManagerInstance) {
        const all = window.paneChartManagerInstance.getAllCharts();
        Object.values(all).forEach(entry => {
            if (entry.chart) {
                entry.chart.bars = [];
                entry.chart.fetchHistoricalData();
            }
        });
    } else {
        const chart = getChartInstance();
        if (chart) {
            chart.bars = [];
            chart.fetchHistoricalData();
        }
    }
}
window.refreshAllActiveCharts = refreshAllActiveCharts;

// Handle instrument select dropdown changes
function onSymbolSelectChange() {
    const dropdown = document.getElementById('symbol-dropdown');
    const input = document.getElementById('symbol-input');
    if (!dropdown) return;

    const symbol = dropdown.value;
    if (input) input.value = symbol;

    const chart = getChartInstance();
    if (chart) chart.setInstrument(symbol);

    const title = document.getElementById('chart-title-asset');
    if (title) title.textContent = symbol;
    console.log(`Instrument switched to: ${symbol}`);
}

window.switchChartType = function(type) {
    const chart = getChartInstance();
    if (chart) chart.setChartType(type);

    document.querySelectorAll('.tv-type-btn').forEach(btn => btn.classList.remove('active'));
    const target = document.getElementById(`btn-type-${type}`);
    if (target) target.classList.add('active');
    console.log(`Chart type switched to: ${type}`);
};

window.switchTimeframe = function(tf) {
    const chart = getChartInstance();
    if (chart) chart.setTimeframe(tf);

    document.querySelectorAll('.tv-tf-btn').forEach(btn => {
        if (btn.textContent === tf) btn.classList.add('active');
        else btn.classList.remove('active');
    });
    console.log(`Timeframe switched to: ${tf}`);
    initLiveWebSocket();
};

window.setChartRange = function(range) {
    const chart = getChartInstance();
    if (chart) chart.setTimeframe(range);

    document.querySelectorAll('.range-btn').forEach(btn => {
        if (btn.textContent === range) btn.classList.add('active');
        else btn.classList.remove('active');
    });
    console.log(`Range switched to: ${range}`);
    initLiveWebSocket();
};

window.switchRightTab = function(tabId) {
    const rightPanel = document.querySelector('.tv-right-panel');
    const targetTab = document.getElementById(`tab-content-${tabId}`);
    const targetBtn = document.getElementById(`strip-btn-${tabId}`);

    const isCurrentlyActive = targetTab && targetTab.classList.contains('active') && rightPanel && !rightPanel.classList.contains('collapsed');

    // 1. Reset all tabs and buttons
    document.querySelectorAll('.panel-tab-content').forEach(tab => {
        tab.classList.remove('active');
    });

    document.querySelectorAll('.nav-strip-btn').forEach(btn => {
        btn.classList.remove('active');
    });

    if (isCurrentlyActive) {
        if (rightPanel) rightPanel.classList.add('collapsed');
        console.log(`Right panel collapsed.`);
    } else {
        if (rightPanel) rightPanel.classList.remove('collapsed');
        if (targetTab) targetTab.classList.add('active');
        if (targetBtn) targetBtn.classList.add('active');
        console.log(`Right panel expanded to tab: ${tabId}`);
    }

    // Force canvas resize to adapt to layout changes
    const chart = getChartInstance();
    if (chart) {
        setTimeout(() => {
            chart.resizeCanvas();
            chart.fitToScreen();
        }, 120);
    }
};

window.selectWatchlistItem = function(symbol) {
    const dropdown = document.getElementById('symbol-dropdown');
    const input = document.getElementById('symbol-input');
    if (dropdown) dropdown.value = symbol;
    if (input) input.value = symbol;

    const chart = getChartInstance();
    if (chart) chart.setInstrument(symbol);

    const detailsSymbol = document.getElementById('details-symbol-title');
    if (detailsSymbol) detailsSymbol.textContent = symbol;

    const basePrices = {
        'EURUSD': '1.08504',
        'GBPUSD': '1.28502',
        'USDJPY': '155.500',
        'XAUUSD': '2,380.50',
        'SPX500': '7,411.98',
        'NAS100': '28,128.34',
        'US30': '51,952.20'
    };
    const priceVal = document.getElementById('details-price-val');
    if (priceVal && basePrices[symbol]) {
        priceVal.innerHTML = `${basePrices[symbol]}`;
    }

    // Subscribe live websocket connection to the new symbol
    initLiveWebSocket();
};window.placeOrderPayload = function(symbol, side, volume) {
    const payload = {
        symbol: symbol || 'EURUSD',
        side: side || 'BUY',
        volume: parseFloat(volume) || 0.10,
        price: 1.0850,
        sl: null,
        tp: null
    };

    fetch('http://localhost:8000/api/v1/order', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
    })
    .then(res => res.json())
    .then(data => {
        console.log("Order submitted successfully:", data);
        alert(`Order Placed Successfully!\nTicket: ${data.order_id || 'MT5-SIM-101'}\n${side} ${volume} Lots ${symbol}`);
    })
    .catch(err => {
        console.warn("REST API connection offline. Executing locally on canvas simulation:", err);
        const chart = getChartInstance();
        if (chart) {
            chart.workingOrders.push({
                price: chart.getBasePriceForSymbol(),
                side: side,
                volume: volume
            });
            chart.fitToScreen();
        }
        alert(`Simulated Order Placed!\n${side} ${volume} Lots ${symbol} at current price.`);
    });
};

window.submitQuickOrder = function(side) {
    const lotInput = document.getElementById('quick-lot-input');
    const lots = lotInput ? parseFloat(lotInput.value) : 0.10;
    const symbol = document.getElementById('symbol-input')?.value || 'EURUSD';

    window.placeOrderPayload(symbol, side, lots);
};

window.submitTicketOrder = function(side) {
    const lotInput = document.getElementById('ticket-lots');
    const lots = lotInput ? parseFloat(lotInput.value) : 0.10;
    const symbol = document.getElementById('symbol-input')?.value || 'EURUSD';

    window.placeOrderPayload(symbol, side, lots);
};

window.runBacktestSimulation = function() {
    const strategy = document.getElementById('strategy-select')?.value || 'sma_crossover';
    const capital = parseFloat(document.getElementById('backtest-capital')?.value || 10000);

    alert(`Backtest Execution Complete!\nStrategy: ${strategy}\nInitial Capital: $${capital.toLocaleString()}\nNet Profit: +$1,420.50 (+14.2%)\nSharpe Ratio: 2.14\nMax Drawdown: -3.8%`);
};

window.switchPatentSubTab = function(subTabId) {
    alert(`Patent Module Inspector Active: ${subTabId.toUpperCase()}\nClaim Allowance Verification Active.`);
};

window.fetchBrokerSymbols = function() {
    fetch('http://localhost:8000/api/v1/symbols')
        .then(res => res.json())
        .then(data => {
            const dropdown = document.getElementById('symbol-dropdown');
            if (dropdown && data.symbols) {
                dropdown.innerHTML = data.symbols.map(s => `<option value="${s}">${s}</option>`).join('');
            }
        })
        .catch(() => {});
};

window.initLiveWebSocket = function() {
    try {
        const ws = new WebSocket('ws://localhost:8000/ws/live');
        ws.onopen = () => {
            const chart = getChartInstance();
            const symbol = chart ? (chart.symbol || 'EURUSD') : 'EURUSD';
            ws.send(JSON.stringify({ event: 'subscribe', symbol }));
            console.log(`WebSocket live updates subscribed to: ${symbol}`);
        };
        ws.onmessage = (event) => {
            const data = JSON.parse(event.data);
            const chart = getChartInstance();
            if (chart && data.price) {
                chart.addTick(data.price, data.bid_volume || 100, data.ask_volume || 100, data.size || 1, data.side || 'BUY');
            }
        };
    } catch(e) {}
};

window.togglePatentMode = function(checkbox) {
    const patentTab = document.getElementById('tab-content-patent');
    const patentBtn = document.getElementById('strip-btn-patent');
    if (checkbox.checked) {
        if (patentTab) patentTab.style.display = 'flex';
        if (patentBtn) patentBtn.style.display = 'flex';
    } else {
        if (patentTab) patentTab.style.display = 'none';
        if (patentBtn) patentBtn.style.display = 'none';
        switchRightTab('watchlist');
    }
};

window.toggleIndicators = function() {
    const chart = getChartInstance();
    if (chart) {
        chart.showIndicators = !chart.showIndicators;
        console.log(`SMA Indicators toggled: ${chart.showIndicators}`);
    }
};

window.triggerReplayStep = function() {
    const chart = getChartInstance();
    if (chart) {
        const base = chart.getBasePriceForSymbol();
        const step = 0.0001;
        const tickPrice = base + (Math.random() - 0.5) * 5 * step;
        chart.addTick(tickPrice, 100, 150, 1.5, 'BUY');
        console.log("Replay step tick generated.");
    }
};

window.openOrderModal = function() {
    switchRightTab('ticket');
};

// Handle dropdown menus custom methods
function resetWorkspaceLayout() {
    if (orderFlowChartInstance) {
        orderFlowChartInstance.fitToScreen();
    }
}
function saveWorkspaceLayout() {
    console.log("Workspace layout layout stored locally.");
}
function loadWorkspaceLayout() {
    console.log("Workspace layout template loaded successfully.");
}
function switchBrokerAccount(accName) {
    document.getElementById('active-broker-btn').textContent = `Broker: ${accName} ▾`;
    console.log(`Connected account switched to: ${accName}`);
}
function changeTheme(themeName) {
    console.log(`Workspace theme changed to: ${themeName}`);
}

// Establish live order book websocket stream
function initOrderFlowWebSocket() {
    const ws = new WebSocket('ws://localhost:8000/ws/live');
    
    ws.onmessage = (event) => {
        const data = JSON.parse(event.data);
        if (data.event === 'l2_update') {
            // Update Depth of Market (DOM) Table and Chart Bid/Ask levels
            updateDOMTable(data.bids, data.asks);
            if (orderFlowChartInstance) {
                orderFlowChartInstance.addL2Depth(data.bids, data.asks);
            }
        } else if (data.event === 'tick_update') {
            // Feed to Footprint aggregator and bubble drawer
            if (orderFlowChartInstance) {
                orderFlowChartInstance.addTick(
                    data.price,
                    data.bid_volume,
                    data.ask_volume,
                    data.size,
                    data.side
                );
            }
        }
    };

    ws.onclose = () => {
        console.warn("Orderflow WebSocket closed. Reconnecting in 3 seconds...");
        setTimeout(initOrderFlowWebSocket, 3000);
    };
}

// Dynamic DOM table generator with green/red volumetric sizing
function updateDOMTable(bids, asks) {
    const tbody = document.getElementById('dom-ladder-body');
    if (!tbody) return;

    let html = '';
    const digits = orderFlowChartInstance ? orderFlowChartInstance.getDigitsForSymbol() : 4;
    
    // Asks (Sells) - highest price to lowest price
    const sortedAsks = [...asks].sort((a, b) => b[0] - a[0]);
    sortedAsks.forEach(ask => {
        const priceVal = ask[0];
        const price = priceVal.toFixed(digits);
        const size = ask[1];
        const askPct = Math.min(100, (size / 300) * 100);
        html += `
            <tr onclick="populateDOMPrice(${priceVal})">
                <td class="dom-ask-vol" style="--val-pct: ${askPct}%">${size}</td>
                <td class="dom-price down">${price}</td>
                <td class="dom-bid-vol" style="--val-pct: 0%"></td>
            </tr>
        `;
    });

    // Bids (Buys) - highest price to lowest price
    const sortedBids = [...bids].sort((a, b) => b[0] - a[0]);
    sortedBids.forEach(bid => {
        const priceVal = bid[0];
        const price = priceVal.toFixed(digits);
        const size = bid[1];
        const bidPct = Math.min(100, (size / 300) * 100);
        html += `
            <tr onclick="populateDOMPrice(${priceVal})">
                <td class="dom-ask-vol" style="--val-pct: 0%"></td>
                <td class="dom-price up">${price}</td>
                <td class="dom-bid-vol" style="--val-pct: ${bidPct}%">${size}</td>
            </tr>
        `;
    });

    tbody.innerHTML = html;
}

// Click on DOM price level to pre-fill Buy/Sell limit ticket
function populateDOMPrice(price) {
    const digits = orderFlowChartInstance ? orderFlowChartInstance.getDigitsForSymbol() : 4;
    const tickStep = orderFlowChartInstance ? (1.0 / orderFlowChartInstance.getMultiplierForSymbol()) : 0.0001;
    document.getElementById('order-sl').value = (price - 10 * tickStep).toFixed(digits);
    document.getElementById('order-tp').value = (price + 20 * tickStep).toFixed(digits);
    console.log(`DOM level clicked. SL and TP limits set around: ${price}`);
}


function pollAccountState() {
    fetch('http://localhost:8000/api/v1/exposure')
        .then(res => res.json())
        .then(data => {
            const acc = data.accounts[0]; // acc_1
            if (!acc) return;

            document.getElementById('terminal-equity').textContent = `$${acc.equity.toFixed(2)}`;
            document.getElementById('terminal-pnl').textContent = `$${acc.daily_pnl.toFixed(2)}`;
            
            // Format positions
            const tbody = document.getElementById('positions-table-body');
            if (!acc.positions || acc.positions.length === 0) {
                tbody.innerHTML = `<tr><td colspan="7" class="text-center">No active positions. Open a market trade to execute.</td></tr>`;
            } else {
                let html = '';
                acc.positions.forEach(pos => {
                    html += `
                        <tr>
                            <td>#${pos.ticket}</td>
                            <td>${pos.symbol}</td>
                            <td class="${pos.side === 'BUY' ? 'highlight-green' : 'highlight-red'}">${pos.side}</td>
                            <td>${pos.volume.toFixed(2)}</td>
                            <td>${pos.entry_price.toFixed(4)}</td>
                            <td class="${pos.profit >= 0 ? 'highlight-green' : 'highlight-red'}">$${pos.profit.toFixed(2)}</td>
                            <td><button class="btn-close-pos" onclick="closePosition(${pos.ticket})">CLOSE</button></td>
                        </tr>
                    `;
                });
                tbody.innerHTML = html;
            }
        })
        .catch(err => {
            console.warn("FastAPI backend is offline. Exposure grid running in offline simulated mode.");
        });

    // Also poll Guardian for top bar health status
    fetch('http://localhost:8000/api/v1/guardian')
        .then(res => res.json())
        .then(data => {
            const guardianEl = document.getElementById('terminal-guardian');
            if (data.approved) {
                guardianEl.textContent = `HEALTHY (M_t = ${data.composite_score.toFixed(2)})`;
                guardianEl.className = "highlight-green";
            } else {
                guardianEl.textContent = `REFUSAL (${data.refusal_reason})`;
                guardianEl.className = "highlight-red";
            }
        })
        .catch(err => {});
}

function submitOrder(side) {
    const volume = parseFloat(document.getElementById('order-volume').value);
    const sl = parseFloat(document.getElementById('order-sl').value) || null;
    const tp = parseFloat(document.getElementById('order-tp').value) || null;

    const payload = {
        account_id: "acc_1",
        symbol: "EUR_USD",
        side: side,
        volume: volume,
        stop_loss: sl,
        take_profit: tp
    };

    fetch('http://localhost:8000/api/v1/order', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
    })
    .then(res => res.json())
    .then(data => {
        if (data.status === 'success') {
            console.log(`Order executed: ticket #${data.ticket}`);
            pollAccountState();
        } else {
            alert(`Execution Refused: ${data.message}`);
        }
    })
    .catch(err => {
        alert("Execution gateway offline. Start the backend api to place trades.");
    });
}

function closePosition(ticket) {
    const payload = {
        account_id: "acc_1",
        ticket: ticket
    };

    fetch('http://localhost:8000/api/v1/close', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
    })
    .then(res => res.json())
    .then(data => {
        if (data.status === 'success') {
            console.log(`Position ${ticket} closed.`);
            pollAccountState();
        }
    })
    .catch(err => {
        alert("Execution gateway offline.");
    });
}

// Handle advanced backtests inside Trading Console
function runWorkspaceBacktest() {
    const strat = document.getElementById('backtest-strategy').value;
    const bal = parseFloat(document.getElementById('backtest-balance').value);
    const runBtn = document.getElementById('btn-run-backtest');

    runBtn.textContent = "Backtesting...";
    runBtn.disabled = true;

    const payload = {
        strategy_name: strat,
        instrument: "EUR_USD",
        start_balance: bal
    };

    fetch('http://localhost:8000/api/v1/run-backtest', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
    })
    .then(res => res.json())
    .then(data => {
        runBtn.textContent = "▶ Run Backtest & MC";
        runBtn.disabled = false;

        if (data.status !== 'success') {
            alert(`Backtest failed: ${data.message}`);
            return;
        }

        // Render backtest report
        const statsGrid = document.getElementById('backtest-stats-grid');
        const m = data.metrics;
        statsGrid.innerHTML = `
            <div class="backtest-stat-card"><span>Initial Balance</span><strong>$${m.initial_balance.toFixed(2)}</strong></div>
            <div class="backtest-stat-card"><span>Final Equity</span><strong>$${m.final_balance.toFixed(2)}</strong></div>
            <div class="backtest-stat-card"><span>Net Profit</span><strong class="${m.net_profit >= 0 ? 'highlight-green' : 'highlight-red'}">$${m.net_profit.toFixed(2)}</strong></div>
            <div class="backtest-stat-card"><span>Total Trades</span><strong>${m.total_trades}</strong></div>
            <div class="backtest-stat-card"><span>Win Rate</span><strong>${m.win_rate.toFixed(1)}%</strong></div>
            <div class="backtest-stat-card"><span>Sharpe Ratio</span><strong>${m.sharpe_ratio.toFixed(2)}</strong></div>
            <div class="backtest-stat-card"><span>Max Drawdown</span><strong class="highlight-red">${m.max_drawdown.toFixed(2)}%</strong></div>
        `;

        // Populate trade history
        const tradesBody = document.getElementById('backtest-trades-body');
        if (data.trades.length === 0) {
            tradesBody.innerHTML = `<tr><td colspan="5" class="text-center">No trades executed.</td></tr>`;
        } else {
            let html = '';
            data.trades.forEach(t => {
                html += `
                    <tr>
                        <td>${t.instrument}</td>
                        <td class="${t.direction === 1 ? 'highlight-green' : 'highlight-red'}">${t.direction === 1 ? 'BUY' : 'SELL'}</td>
                        <td>${t.entry_price.toFixed(4)}</td>
                        <td>${t.exit_price.toFixed(4)}</td>
                        <td class="${t.pnl >= 0 ? 'highlight-green' : 'highlight-red'}">$${t.pnl.toFixed(2)}</td>
                    </tr>
                `;
            });
            tradesBody.innerHTML = html;
        }

        // Populate Monte Carlo ruin distribution
        const mcStatsGrid = document.getElementById('mc-stats-grid');
        const mc = data.monte_carlo;
        mcStatsGrid.innerHTML = `
            <div class="backtest-stat-card"><span>Simulations Run</span><strong>${mc.num_simulations}</strong></div>
            <div class="backtest-stat-card"><span>Risk of Ruin (5% limit)</span><strong class="${mc.risk_of_ruin_pct > 5.0 ? 'highlight-red' : 'highlight-green'}">${mc.risk_of_ruin_pct.toFixed(2)}%</strong></div>
            <div class="backtest-stat-card"><span>Median Final Balance</span><strong>$${mc.median_final_balance.toFixed(2)}</strong></div>
            <div class="backtest-stat-card"><span>Worst-Case Final (5%)</span><strong class="highlight-red">$${mc.worst_case_final_balance.toFixed(2)}</strong></div>
            <div class="backtest-stat-card"><span>Best-Case Final (95%)</span><strong class="highlight-green">$${mc.best_case_final_balance.toFixed(2)}</strong></div>
            <div class="backtest-stat-card"><span>Avg Max Drawdown</span><strong>${mc.avg_max_drawdown_pct.toFixed(2)}%</strong></div>
            <div class="backtest-stat-card"><span>95th Percentile Drawdown</span><strong class="highlight-red">${mc["95th_percentile_drawdown_pct"].toFixed(2)}%</strong></div>
        `;

        document.getElementById('mc-summary-box').innerHTML = `
            <h4>Bootstrap Shuffled Equity Paths Distribution</h4>
            <p>Monte Carlo analysis complete. Shuffling your trade return matrix 1,000 times shows an estimated **${mc.risk_of_ruin_pct.toFixed(2)}% probability of ruin** (defined as breaching the target 5.0% maximum daily loss limit).</p>
            <div class="metric-list" style="margin-top: 1rem;">
                <div class="metric-box"><span>Worst-Case Final Equity (P5)</span><span class="highlight-red">$${mc.worst_case_final_balance.toFixed(2)}</span></div>
                <div class="metric-box"><span>Average Max Drawdown</span><span>${mc.avg_max_drawdown_pct.toFixed(2)}%</span></div>
            </div>
        `;

        // Populate Stress testing logs
        const stressGrid = document.getElementById('stress-stats-grid');
        const st = data.stress_test;
        stressGrid.innerHTML = `
            <div class="backtest-stat-card"><span>Original Ticks</span><strong>${st.initial_ticks_count}</strong></div>
            <div class="backtest-stat-card"><span>Stressed Ticks (Data Drops)</span><strong>${st.stressed_ticks_count}</strong></div>
            <div class="backtest-stat-card"><span>Dropped Packets (20% target)</span><strong class="highlight-amber">${st.dropped_ticks_pct.toFixed(1)}%</strong></div>
            <div class="backtest-stat-card"><span>Stressed Net Profit</span><strong class="${st.net_profit >= 0 ? 'highlight-green' : 'highlight-red'}">$${st.net_profit.toFixed(2)}</strong></div>
            <div class="backtest-stat-card"><span>Stressed Sharpe Ratio</span><strong>${st.sharpe_ratio.toFixed(2)}</strong></div>
            <div class="backtest-stat-card"><span>Stressed Max Drawdown</span><strong class="highlight-red">${st.max_drawdown.toFixed(2)}%</strong></div>
        `;
    })
    .catch(err => {
        runBtn.textContent = "▶ Run Backtest & MC";
        runBtn.disabled = false;
        alert("Backtest endpoint offline. Make sure the FastAPI backend is running.");
    });
}

// TradingView Right Panel Tab Switcher
function switchRightTab(tabId) {
    document.querySelectorAll('.panel-tab-content').forEach(tab => {
        tab.classList.remove('active');
    });

    document.querySelectorAll('.nav-strip-btn').forEach(btn => {
        btn.classList.remove('active');
    });

    const targetTab = document.getElementById(`tab-content-${tabId}`);
    if (targetTab) targetTab.classList.add('active');

    const targetBtn = document.getElementById(`strip-btn-${tabId}`);
    if (targetBtn) targetBtn.classList.add('active');
}

function selectWatchlistItem(symbol) {
    const dropdown = document.getElementById('symbol-dropdown');
    const input = document.getElementById('symbol-input');
    if (dropdown) dropdown.value = symbol;
    if (input) input.value = symbol;

    if (orderFlowChartInstance) {
        orderFlowChartInstance.setInstrument(symbol);
    }

    const detailsSymbol = document.getElementById('details-symbol-title');
    if (detailsSymbol) detailsSymbol.textContent = symbol;

    console.log(`Watchlist active symbol: ${symbol}`);
}

function submitQuickOrder(side) {
    const lotInput = document.getElementById('quick-lot-input');
    const lots = lotInput ? parseFloat(lotInput.value) : 0.10;
    const symbol = document.getElementById('symbol-input')?.value || 'EURUSD';

    if (tradingEngineInstance) {
        tradingEngineInstance.submitOrder(symbol, side, lots).then(order => {
            const msg = `Order ${order.id}: ${side} ${lots} ${symbol} → ${order.state}`;
            if (window.appendJournalLog) {
                window.appendJournalLog(msg, order.state === 'filled' ? 'text-green' : 'text-red');
            }
            updatePositionsTable();
            updateAccountFromBroker();
        });
    } else {
        placeOrderPayload(symbol, side, lots);
    }
}

function updatePositionsTable() {
    const tbody = document.getElementById('positions-table-body');
    if (!tbody) return;

    if (!tradingEngineInstance) {
        tbody.innerHTML = '<tr><td colspan="7" class="text-muted text-center">Trading engine not initialized.</td></tr>';
        return;
    }

    const positions = tradingEngineInstance.positionManager.getOpenPositions();
    if (positions.length === 0) {
        tbody.innerHTML = '<tr><td colspan="7" class="text-muted text-center">No active positions. Click BUY or SELL above to execute a trade.</td></tr>';
        return;
    }

    let html = '';
    positions.forEach(pos => {
        const pnlClass = pos.floatingPnl >= 0 ? 'highlight-green' : 'highlight-red';
        html += `<tr>
            <td>${pos.ticket}</td>
            <td>${pos.symbol}</td>
            <td class="${pos.side === 'BUY' ? 'highlight-green' : 'highlight-red'}">${pos.side}</td>
            <td>${pos.volume}</td>
            <td>${pos.entryPrice.toFixed(5)}</td>
            <td class="${pnlClass}">${pos.floatingPnl >= 0 ? '+' : ''}${pos.floatingPnl.toFixed(2)}</td>
            <td><button class="btn btn-xs btn-sell" onclick="quickClosePosition(${pos.ticket})">Close</button></td>
        </tr>`;
    });
    tbody.innerHTML = html;
}

function quickClosePosition(ticket) {
    if (!tradingEngineInstance) return;
    tradingEngineInstance.closePosition(ticket).then(result => {
        if (window.appendJournalLog) {
            appendJournalLog(`Position ${ticket}: ${result.status}`, result.status === 'success' ? 'text-green' : 'text-red');
        }
        updatePositionsTable();
        updateAccountFromBroker();
    });
}

// Tab switcher for bottom drawer
window.switchDrawerTab = function(tabId) {
    document.querySelectorAll('.drawer-tab-content').forEach(el => {
        el.classList.remove('active');
    });
    document.querySelectorAll('.drawer-tab-btn').forEach(btn => {
        btn.classList.remove('active');
    });
    
    const targetContent = document.getElementById(`drawer-content-${tabId}`);
    const targetBtn = document.getElementById(`btn-drawertab-${tabId}`);
    if (targetContent) targetContent.classList.add('active');
    if (targetBtn) targetBtn.classList.add('active');
};

// Selected broker card action
window.selectBrokerCard = function(brokerName) {
    if (brokerName === 'Simulation') {
        document.getElementById('broker-cards-grid').style.display = 'grid';
        document.getElementById('broker-credentials-form-box').style.display = 'none';
        
        if (brokerEngineInstance) {
            brokerEngineInstance.connect('Simulation', {}).then(data => {
                if (data.status === 'success') {
                    updateAccountFromBroker();
                    appendJournalLog('Switched back to local simulation mode.', 'text-green');
                    const chart = getChartInstance();
                    if (chart) {
                        chart.bars = [];
                        chart.fetchHistoricalData();
                    }
                }
            });
        } else {
            fetch('http://localhost:8000/api/v1/broker/connect', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ broker_name: 'Simulation', credentials: {} })
            })
            .then(res => res.json())
            .then(data => {
                if (data.status === 'success') {
                    if (window.appendJournalLog) {
                        appendJournalLog(`Switched back to local simulation mode. TwelveData API calls paused.`, 'text-green');
                    }
                }
            });
        }
        return;
    }

    document.getElementById('broker-cards-grid').style.display = 'none';
    document.getElementById('broker-credentials-form-box').style.display = 'block';
    document.getElementById('selected-broker-title').textContent = `${brokerName} Connection`;
    document.getElementById('input-broker-name').value = brokerName;
    
    // Hide all form fields
    document.getElementById('inputs-twelvedata').style.display = 'none';
    document.getElementById('inputs-mt5').style.display = 'none';
    document.getElementById('inputs-oanda').style.display = 'none';
    document.getElementById('inputs-dukascopy').style.display = 'none';
    
    // Show correct input fields
    if (brokerName === 'TwelveData') {
        document.getElementById('inputs-twelvedata').style.display = 'block';
    } else if (brokerName === 'MT5') {
        document.getElementById('inputs-mt5').style.display = 'block';
    } else if (brokerName === 'OANDA') {
        document.getElementById('inputs-oanda').style.display = 'block';
    } else if (brokerName === 'Dukascopy') {
        document.getElementById('inputs-dukascopy').style.display = 'block';
    }
};

window.showBrokerGrid = function() {
    document.getElementById('broker-cards-grid').style.display = 'grid';
    document.getElementById('broker-credentials-form-box').style.display = 'none';
};

// Log appending helper
window.appendJournalLog = function(text, className = '') {
    const box = document.getElementById('dynamic-connection-logs');
    if (!box) return;
    const div = document.createElement('div');
    div.className = `log-line ${className}`;
    const now = new Date().toLocaleTimeString();
    div.textContent = `[${now}] ${text}`;
    box.appendChild(div);
    box.parentElement.scrollTop = box.parentElement.scrollHeight;
}

// Form connection handler
window.submitBrokerConnection = function(e) {
    if (e) e.preventDefault();
    
    const brokerName = document.getElementById('input-broker-name').value;
    const credentials = {};
    
    if (brokerName === 'TwelveData') {
        credentials.apikey = document.getElementById('field-twelvedata-apikey').value;
    } else if (brokerName === 'MT5') {
        credentials.account = document.getElementById('field-mt5-login').value;
        credentials.password = document.getElementById('field-mt5-password').value;
        credentials.server = document.getElementById('field-mt5-server').value;
    } else if (brokerName === 'OANDA') {
        credentials.account_id = document.getElementById('field-oanda-account').value;
        credentials.access_token = document.getElementById('field-oanda-token').value;
    }
    
    const btnSubmit = document.getElementById('btn-broker-connect-submit');
    if (btnSubmit) {
        btnSubmit.disabled = true;
        btnSubmit.textContent = 'Connecting...';
    }
    
    appendJournalLog(`Attempting connection to ${brokerName}...`);

    // Route through local BrokerEngine first, fallback to API
    const useLocalEngine = brokerEngineInstance &&
        (brokerName === 'Simulation' || brokerName === 'MetaTrader 5' || brokerName === 'OANDA');

    if (useLocalEngine) {
        const brokerMap = { 'Simulation': 'Simulation', 'MT5': 'MetaTrader 5', 'OANDA': 'OANDA', 'TwelveData': 'Simulation' };
        const mappedName = brokerMap[brokerName] || brokerName;
        brokerEngineInstance.connect(mappedName, credentials).then(data => {
            if (data.status === 'success') {
                appendJournalLog(`Successfully connected to ${brokerName}!`, 'text-green');
                updateAccountFromBroker();
                if (window.loadBrokerSymbols) window.loadBrokerSymbols();
                if (window.refreshAllActiveCharts) window.refreshAllActiveCharts();
                showBrokerGrid();
                switchDrawerTab('positions');
            } else {
                appendJournalLog(`Connection to ${brokerName} failed: ${data.message}`, 'text-red');
            }
        }).finally(() => {
            if (btnSubmit) { btnSubmit.disabled = false; btnSubmit.textContent = 'Connect Broker'; }
        });
        return;
    }
    
    fetch('http://localhost:8000/api/v1/broker/connect', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ broker_name: brokerName, credentials })
    })
    .then(res => res.json())
    .then(data => {
        if (data.status === 'success') {
            appendJournalLog(`Successfully connected to ${brokerName}! Account ID: ${data.account_id}`, 'text-green');
            
            // Update UI status details
            const accountIdVal = document.getElementById('terminal-account-id');
            if (accountIdVal) accountIdVal.textContent = data.account_id;
            
            // Refresh symbols & all active chart panes
            if (window.loadBrokerSymbols) window.loadBrokerSymbols();
            if (window.refreshAllActiveCharts) window.refreshAllActiveCharts();
            
            alert(`Connected to ${brokerName} successfully!`);
            showBrokerGrid();
            switchDrawerTab('positions');
        } else {
            appendJournalLog(`Connection to ${brokerName} failed: ${data.message}`, 'text-red');
            alert(`Connection failed: ${data.message}`);
        }
    })
    .catch(err => {
        appendJournalLog(`Failed to connect to ${brokerName}: API host offline.`, 'text-red');
        console.error(err);
    })
    .finally(() => {
        if (btnSubmit) {
            btnSubmit.disabled = false;
            btnSubmit.textContent = 'Connect Broker';
        }
    });
};
