/**
 * TrustLedger — Interactive Provenance Graph Canvas Renderer (dag_renderer.js)
 * Implements interactive rendering of W3C-PROV Directed Acyclic Graphs (Pi_t = (V, E, W)),
 * BFS path distance calculation d_prov, and active anchor decay weight visualization.
 */

class DAGGraphRenderer {
    constructor(canvasId, inspectBarId) {
        this.canvas = document.getElementById(canvasId);
        if (!this.canvas) return;
        this.ctx = this.canvas.getContext('2d');
        this.inspectBar = document.getElementById(inspectBarId);
        
        this.nodes = [];
        this.edges = [];
        this.anchorNodeId = null;
        this.kernelScale = 1.0;
        this.topologyScenario = 'branching';

        this.hoveredNode = null;
        this.animFrameId = null;
        this.pulsePhase = 0;

        this.initEventListeners();
        this.loadScenario('branching');
        this.startAnimation();
    }

    initEventListeners() {
        this.canvas.addEventListener('mousemove', (e) => this.handleMouseMove(e));
        this.canvas.addEventListener('click', (e) => this.handleClick(e));
    }

    loadScenario(type) {
        this.topologyScenario = type;
        this.nodes = [];
        this.edges = [];

        if (type === 'branching') {
            // Parallel Branching DAG: Branch A (corrupted) vs Branch B (clean)
            this.nodes = [
                { id: 'ev_1', label: 'News Feed Alpha', type: 'evidence', x: 120, y: 140, depth: 0, time: 1000 },
                { id: 'ev_2', label: 'Tick Feed Beta', type: 'evidence', x: 120, y: 360, depth: 0, time: 1000 },
                
                // Branch A (Corrupted / High Variance)
                { id: 'a_1', label: 'Signal Alpha_1 (Corrupt)', type: 'corrupt', x: 300, y: 120, depth: 1, time: 1060 },
                { id: 'a_2', label: 'Signal Alpha_2 (Shock)', type: 'corrupt', x: 500, y: 120, depth: 2, time: 1120 },
                { id: 'a_3', label: 'Execution Fill A_3', type: 'corrupt', x: 680, y: 120, depth: 3, time: 1180 },

                // Branch B (Clean / High Precision)
                { id: 'b_1', label: 'Signal Beta_1 (Clean)', type: 'clean', x: 300, y: 380, depth: 1, time: 1060 },
                { id: 'b_2', label: 'Signal Beta_2 (Valid)', type: 'clean', x: 500, y: 380, depth: 2, time: 1120 },
                { id: 'b_3', label: 'Execution Fill B_3', type: 'clean', x: 680, y: 380, depth: 3, time: 1180 }
            ];

            this.edges = [
                { source: 'ev_1', target: 'a_1' },
                { source: 'a_1', target: 'a_2' },
                { source: 'a_2', target: 'a_3' },

                { source: 'ev_2', target: 'b_1' },
                { source: 'b_1', target: 'b_2' },
                { source: 'b_2', target: 'b_3' }
            ];

            this.anchorNodeId = 'b_3';
        } else {
            // Sequential Execution Chain
            this.nodes = [
                { id: 's_0', label: 'Market Ingestion s0', type: 'evidence', x: 100, y: 250, depth: 0, time: 1000 },
                { id: 's_1', label: 'Execution Node s1', type: 'clean', x: 250, y: 250, depth: 1, time: 1060 },
                { id: 's_2', label: 'Execution Node s2', type: 'clean', x: 400, y: 250, depth: 2, time: 1120 },
                { id: 's_3', label: 'Execution Node s3', type: 'clean', x: 550, y: 250, depth: 3, time: 1180 },
                { id: 's_4', label: 'Execution Node s4 (Anchor)', type: 'clean', x: 700, y: 250, depth: 4, time: 1240 }
            ];

            this.edges = [
                { source: 's_0', target: 's_1' },
                { source: 's_1', target: 's_2' },
                { source: 's_2', target: 's_3' },
                { source: 's_3', target: 's_4' }
            ];

            this.anchorNodeId = 's_4';
        }

        this.updateAnchorSelectOptions();
        this.render();
    }

    updateAnchorSelectOptions() {
        const select = document.getElementById('anchor-select');
        if (!select) return;
        select.innerHTML = '';

        this.nodes.forEach(node => {
            const opt = document.createElement('option');
            opt.value = node.id;
            opt.textContent = `${node.label} (${node.id})`;
            if (node.id === this.anchorNodeId) opt.selected = true;
            select.appendChild(opt);
        });
    }

    setKernelScale(scale) {
        this.kernelScale = scale;
        this.render();
    }

    setAnchorNode(nodeId) {
        this.anchorNodeId = nodeId;
        const select = document.getElementById('anchor-select');
        if (select) select.value = nodeId;
        this.render();
    }

    /**
     * Computes BFS shortest path hop count between startId and targetId.
     */
    computeBFSHopDistance(startId, targetId) {
        if (startId === targetId) return 0;
        
        const adj = {};
        this.nodes.forEach(n => adj[n.id] = []);
        this.edges.forEach(e => {
            adj[e.source].push(e.target);
            adj[e.target].push(e.source);
        });

        const visited = new Set();
        const queue = [[startId, 0]];

        while (queue.length > 0) {
            const [curr, hops] = queue.shift();
            if (curr === targetId) return hops;

            if (!visited.has(curr)) {
                visited.add(curr);
                (adj[curr] || []).forEach(neighbor => {
                    if (!visited.has(neighbor)) {
                        queue.push([neighbor, hops + 1]);
                    }
                });
            }
        }
        return Infinity;
    }

    computeDecayWeight(nodeId) {
        if (!this.anchorNodeId) return 1.0;
        const hops = this.computeBFSHopDistance(nodeId, this.anchorNodeId);
        if (hops === Infinity) return 0.0;
        
        const d_prov = hops;
        return Math.exp(-d_prov / Math.max(0.1, this.kernelScale));
    }

    handleMouseMove(e) {
        const rect = this.canvas.getBoundingClientRect();
        const mouseX = e.clientX - rect.left;
        const mouseY = e.clientY - rect.top;

        this.hoveredNode = null;
        for (const node of this.nodes) {
            const dist = Math.hypot(node.x - mouseX, node.y - mouseY);
            if (dist <= 24) {
                this.hoveredNode = node;
                break;
            }
        }

        if (this.hoveredNode) {
            const hops = this.computeBFSHopDistance(this.hoveredNode.id, this.anchorNodeId);
            const w_i = this.computeDecayWeight(this.hoveredNode.id);
            const hopsText = hops === Infinity ? 'Unreachable (Disconnected Subgraph)' : `${hops} hops`;
            this.inspectBar.innerHTML = `Node: <strong>${this.hoveredNode.label}</strong> | BFS Distance: <strong>${hopsText}</strong> | Provenance Decay Weight (w<sub>i</sub>): <strong>${w_i.toFixed(4)}</strong>`;
        } else {
            this.inspectBar.innerHTML = `Click any node to set active anchor. Hover to inspect BFS path distance (d<sub>prov</sub>) & weight (w<sub>i</sub>).`;
        }
    }

    handleClick(e) {
        if (this.hoveredNode) {
            this.setAnchorNode(this.hoveredNode.id);
        }
    }

    startAnimation() {
        const animate = () => {
            this.pulsePhase = (this.pulsePhase + 0.03) % (Math.PI * 2);
            this.render();
            this.animFrameId = requestAnimationFrame(animate);
        };
        animate();
    }

    render() {
        this.ctx.clearRect(0, 0, this.canvas.width, this.canvas.height);

        // Draw background grid lines
        this.ctx.strokeStyle = 'rgba(255, 255, 255, 0.03)';
        this.ctx.lineWidth = 1;
        for (let x = 0; x < this.canvas.width; x += 40) {
            this.ctx.beginPath();
            this.ctx.moveTo(x, 0);
            this.ctx.lineTo(x, this.canvas.height);
            this.ctx.stroke();
        }
        for (let y = 0; y < this.canvas.height; y += 40) {
            this.ctx.beginPath();
            this.ctx.moveTo(0, y);
            this.ctx.lineTo(this.canvas.width, y);
            this.ctx.stroke();
        }

        // Draw Causal Edges
        this.edges.forEach(edge => {
            const src = this.nodes.find(n => n.id === edge.source);
            const tgt = this.nodes.find(n => n.id === edge.target);
            if (!src || !tgt) return;

            const isAnchorEdge = (src.id === this.anchorNodeId || tgt.id === this.anchorNodeId);
            this.ctx.beginPath();
            this.ctx.moveTo(src.x, src.y);
            this.ctx.lineTo(tgt.x, tgt.y);
            this.ctx.strokeStyle = isAnchorEdge ? 'rgba(0, 242, 254, 0.6)' : 'rgba(255, 255, 255, 0.15)';
            this.ctx.lineWidth = isAnchorEdge ? 2.5 : 1.5;
            this.ctx.stroke();

            // Draw Edge Arrow
            const angle = Math.atan2(tgt.y - src.y, tgt.x - src.x);
            const headlen = 8;
            const midX = (src.x + tgt.x) / 2;
            const midY = (src.y + tgt.y) / 2;

            this.ctx.beginPath();
            this.ctx.moveTo(midX, midY);
            this.ctx.lineTo(midX - headlen * Math.cos(angle - Math.PI / 6), midY - headlen * Math.sin(angle - Math.PI / 6));
            this.ctx.moveTo(midX, midY);
            this.ctx.lineTo(midX - headlen * Math.cos(angle + Math.PI / 6), midY - headlen * Math.sin(angle + Math.PI / 6));
            this.ctx.strokeStyle = isAnchorEdge ? '#3b82f6' : 'rgba(255, 255, 255, 0.3)';
            this.ctx.stroke();
        });

        // Draw Nodes
        this.nodes.forEach(node => {
            const isAnchor = (node.id === this.anchorNodeId);
            const isHovered = (this.hoveredNode && this.hoveredNode.id === node.id);
            const weight = this.computeDecayWeight(node.id);

            // Node Color Mapping
            let fillStyle = '#6366f1'; // evidence default
            if (node.type === 'clean') fillStyle = '#10b981';
            if (node.type === 'corrupt') fillStyle = '#ef4444';
            if (isAnchor) fillStyle = '#3b82f6';

            // Node Outer Glow
            if (isAnchor || isHovered) {
                this.ctx.beginPath();
                this.ctx.arc(node.x, node.y, 26 + Math.sin(this.pulsePhase) * 3, 0, Math.PI * 2);
                this.ctx.fillStyle = isAnchor ? 'rgba(59, 130, 246, 0.25)' : 'rgba(255, 255, 255, 0.2)';
                this.ctx.fill();
            }

            // Outer Circle Ring representing decay weight w_i
            this.ctx.beginPath();
            this.ctx.arc(node.x, node.y, 20, 0, Math.PI * 2);
            this.ctx.fillStyle = 'rgba(18, 24, 38, 0.9)';
            this.ctx.fill();
            this.ctx.lineWidth = isAnchor ? 3 : 2;
            this.ctx.strokeStyle = fillStyle;
            this.ctx.stroke();

            // Inner Weight Fill Circle
            const innerRadius = Math.max(2, 16 * weight);
            this.ctx.beginPath();
            this.ctx.arc(node.x, node.y, innerRadius, 0, Math.PI * 2);
            this.ctx.fillStyle = fillStyle;
            this.ctx.fill();

            // Node Label Text
            this.ctx.font = '11px "Inter", sans-serif';
            this.ctx.fillStyle = '#f8fafc';
            this.ctx.textAlign = 'center';
            this.ctx.fillText(node.label, node.x, node.y + 36);

            // Weight Badge Text
            this.ctx.font = '10px "JetBrains Mono", monospace';
            this.ctx.fillStyle = weight > 0 ? '#10b981' : '#64748b';
            this.ctx.fillText(`w:${weight.toFixed(2)}`, node.x, node.y - 28);
        });
    }
}
