/**
 * Apex TradingView Terminal — Core Visual Charting Engine & Drawing/Indicator Subsystem
 * Implements a modular, layer-invalidated candlestick canvas framework with drawing plugins and indicators.
 */

// --- UTILITY DATA SOURCE RESOLVER ---
function getSeriesValue(bar, source) {
    if (!bar) return 0;
    switch (source) {
        case 'open': return bar.open;
        case 'high': return bar.high;
        case 'low': return bar.low;
        case 'close': return bar.close;
        case 'hl2': return (bar.high + bar.low) / 2.0;
        case 'hlc3': return (bar.high + bar.low + bar.close) / 3.0;
        case 'ohlc4': return (bar.open + bar.high + bar.low + bar.close) / 4.0;
        case 'typical': return (bar.high + bar.low + bar.close) / 3.0;
        case 'weighted': return (bar.open + bar.high + bar.low + 2.0 * bar.close) / 5.0; // standard weighted close
        default: return bar.close;
    }
}

// --- 1. COMMAND STACK SYSTEM (DRAWINGS) ---
class AddDrawingCommand {
    constructor(manager, drawing) {
        this.manager = manager;
        this.drawing = drawing;
    }
    execute() {
        this.manager.drawings.push(this.drawing);
    }
    undo() {
        const idx = this.manager.drawings.indexOf(this.drawing);
        if (idx !== -1) {
            this.manager.drawings.splice(idx, 1);
        }
    }
}

class DeleteDrawingCommand {
    constructor(manager, drawing) {
        this.manager = manager;
        this.drawing = drawing;
    }
    execute() {
        const idx = this.manager.drawings.indexOf(this.drawing);
        if (idx !== -1) {
            this.manager.drawings.splice(idx, 1);
        }
    }
    undo() {
        this.manager.drawings.push(this.drawing);
    }
}

class MoveDrawingCommand {
    constructor(drawing, deltaBar, deltaPrice) {
        this.drawing = drawing;
        this.deltaBar = deltaBar;
        this.deltaPrice = deltaPrice;
    }
    execute() {
        this.drawing.move(this.deltaBar, this.deltaPrice);
    }
    undo() {
        this.drawing.move(-this.deltaBar, -this.deltaPrice);
    }
}

class ResizeDrawingCommand {
    constructor(drawing, handleId, oldBar, oldPrice, newBar, newPrice) {
        this.drawing = drawing;
        this.handleId = handleId;
        this.oldBar = oldBar;
        this.oldPrice = oldPrice;
        this.newBar = newBar;
        this.newPrice = newPrice;
    }
    execute() {
        this.drawing.resize(this.handleId, this.newBar, this.newPrice);
    }
    undo() {
        this.drawing.resize(this.handleId, this.oldBar, this.oldPrice);
    }
}

class CommandStack {
    constructor() {
        this.undoStack = [];
        this.redoStack = [];
    }
    execute(command) {
        command.execute();
        this.undoStack.push(command);
        this.redoStack = []; 
    }
    undo() {
        if (this.undoStack.length === 0) return;
        const cmd = this.undoStack.pop();
        cmd.undo();
        this.redoStack.push(cmd);
    }
    redo() {
        if (this.redoStack.length === 0) return;
        const cmd = this.redoStack.pop();
        cmd.execute();
        this.undoStack.push(cmd);
    }
}

// --- 2. BASE DRAWING INTERFACE ---
class BaseDrawing {
    constructor(type) {
        this.id = Math.random().toString(36).substring(2, 9);
        this.type = type;
        
        // Metadata
        this.metadata = {
            createdAt: Date.now(),
            modifiedAt: Date.now(),
            visible: true,
            locked: false,
            zIndex: 0,
            groupId: null
        };

        // Styling properties
        this.style = {
            color: '#3b82f6',
            width: 2,
            lineStyle: 'solid', 
            opacity: 1.0,
            font: '12px monospace',
            fillColor: 'rgba(59, 130, 246, 0.1)'
        };

        this.isSelected = false;
    }

    initialize(startBar, startPrice) {
        this.startBar = startBar;
        this.startPrice = startPrice;
        this.endBar = startBar;
        this.endPrice = startPrice;
    }

    draw(ctx, transform) {}
    hitTest(x, y, transform) { return false; }
    getHandles(transform) { return []; }
    move(deltaBar, deltaPrice) {
        if (this.metadata.locked) return;
        this.startBar += deltaBar;
        this.startPrice += deltaPrice;
        this.endBar += deltaBar;
        this.endPrice += deltaPrice;
        this.metadata.modifiedAt = Date.now();
    }
    resize(handleId, currentBar, currentPrice) {
        if (this.metadata.locked) return;
        if (handleId === 'start') {
            this.startBar = currentBar;
            this.startPrice = currentPrice;
        } else if (handleId === 'end') {
            this.endBar = currentBar;
            this.endPrice = currentPrice;
        }
        this.metadata.modifiedAt = Date.now();
    }
    serialize() {
        return {
            id: this.id,
            type: this.type,
            style: { ...this.style },
            metadata: { ...this.metadata },
            startBar: this.startBar,
            startPrice: this.startPrice,
            endBar: this.endBar,
            endPrice: this.endPrice
        };
    }
    deserialize(data) {
        this.id = data.id || this.id;
        this.style = { ...this.style, ...data.style };
        this.metadata = { ...this.metadata, ...data.metadata };
        this.startBar = data.startBar;
        this.startPrice = data.startPrice;
        this.endBar = data.endBar;
        this.endPrice = data.endPrice;
    }
    clone() {
        const cls = new this.constructor();
        cls.deserialize(this.serialize());
        return cls;
    }
    dispose() {}
}

// --- 3. CONCRETE DRAWING PLUGINS ---

class TrendLinePlugin extends BaseDrawing {
    constructor() { super('trendline'); }
    
    draw(ctx, transform) {
        const x1 = transform.barToX(this.startBar);
        const y1 = transform.priceToY(this.startPrice);
        const x2 = transform.barToX(this.endBar);
        const y2 = transform.priceToY(this.endPrice);

        ctx.strokeStyle = this.style.color;
        ctx.lineWidth = this.style.width;
        ctx.globalAlpha = this.style.opacity;
        if (this.style.lineStyle === 'dashed') ctx.setLineDash([4, 4]);

        ctx.beginPath();
        ctx.moveTo(x1, y1);
        ctx.lineTo(x2, y2);
        ctx.stroke();

        ctx.setLineDash([]);
        ctx.globalAlpha = 1.0;
    }

    hitTest(x, y, transform) {
        const x1 = transform.barToX(this.startBar);
        const y1 = transform.priceToY(this.startPrice);
        const x2 = transform.barToX(this.endBar);
        const y2 = transform.priceToY(this.endPrice);

        const l2 = Math.pow(x2 - x1, 2) + Math.pow(y2 - y1, 2);
        if (l2 === 0) return Math.sqrt(Math.pow(x - x1, 2) + Math.pow(y - y1, 2)) < 6;
        let t = ((x - x1) * (x2 - x1) + (y - y1) * (y2 - y1)) / l2;
        t = Math.max(0, Math.min(1, t));
        const dist = Math.sqrt(Math.pow(x - (x1 + t * (x2 - x1)), 2) + Math.pow(y - (y1 + t * (y2 - y1)), 2));
        return dist < 6;
    }

    getHandles(transform) {
        return [
            { id: 'start', x: transform.barToX(this.startBar), y: transform.priceToY(this.startPrice), radius: 5 },
            { id: 'end', x: transform.barToX(this.endBar), y: transform.priceToY(this.endPrice), radius: 5 }
        ];
    }
}

class HorizontalLinePlugin extends BaseDrawing {
    constructor() { super('horizline'); }

    draw(ctx, transform) {
        const y = transform.priceToY(this.startPrice);
        const w = transform.viewport.chartWidth - transform.viewport.rightAxisWidth;

        ctx.strokeStyle = this.style.color;
        ctx.lineWidth = this.style.width;
        ctx.beginPath();
        ctx.moveTo(0, y);
        ctx.lineTo(w, y);
        ctx.stroke();
    }

    hitTest(x, y, transform) {
        const lineY = transform.priceToY(this.startPrice);
        return Math.abs(y - lineY) < 6;
    }

    getHandles(transform) {
        const y = transform.priceToY(this.startPrice);
        const w = transform.viewport.chartWidth - transform.viewport.rightAxisWidth;
        return [
            { id: 'start', x: w / 2.0, y: y, radius: 5 }
        ];
    }

    resize(handleId, currentBar, currentPrice) {
        this.startPrice = currentPrice;
    }
}

class VerticalLinePlugin extends BaseDrawing {
    constructor() { super('vertline'); }

    draw(ctx, transform) {
        const x = transform.barToX(this.startBar);
        const h = transform.mainPlotHeight;

        ctx.strokeStyle = this.style.color;
        ctx.lineWidth = this.style.width;
        ctx.beginPath();
        ctx.moveTo(x, 0);
        ctx.lineTo(x, h);
        ctx.stroke();
    }

    hitTest(x, y, transform) {
        const lineX = transform.barToX(this.startBar);
        return Math.abs(x - lineX) < 6;
    }

    getHandles(transform) {
        const x = transform.barToX(this.startBar);
        const h = transform.mainPlotHeight;
        return [
            { id: 'start', x: x, y: h / 2.0, radius: 5 }
        ];
    }

    resize(handleId, currentBar, currentPrice) {
        this.startBar = currentBar;
    }
}

class RectanglePlugin extends BaseDrawing {
    constructor() { super('rectangle'); }

    draw(ctx, transform) {
        const x1 = transform.barToX(this.startBar);
        const y1 = transform.priceToY(this.startPrice);
        const x2 = transform.barToX(this.endBar);
        const y2 = transform.priceToY(this.endPrice);

        ctx.fillStyle = this.style.fillColor;
        ctx.strokeStyle = this.style.color;
        ctx.lineWidth = this.style.width;

        ctx.fillRect(x1, y1, x2 - x1, y2 - y1);
        ctx.strokeRect(x1, y1, x2 - x1, y2 - y1);
    }

    hitTest(x, y, transform) {
        const x1 = transform.barToX(this.startBar);
        const y1 = transform.priceToY(this.startPrice);
        const x2 = transform.barToX(this.endBar);
        const y2 = transform.priceToY(this.endPrice);

        const minX = Math.min(x1, x2);
        const maxX = Math.max(x1, x2);
        const minY = Math.min(y1, y2);
        const maxY = Math.max(y1, y2);

        return x >= minX - 4 && x <= maxX + 4 && y >= minY - 4 && y <= maxY + 4;
    }

    getHandles(transform) {
        const x1 = transform.barToX(this.startBar);
        const y1 = transform.priceToY(this.startPrice);
        const x2 = transform.barToX(this.endBar);
        const y2 = transform.priceToY(this.endPrice);

        return [
            { id: 'start', x: x1, y: y1, radius: 5 },
            { id: 'end', x: x2, y: y2, radius: 5 }
        ];
    }
}

class TextPlugin extends BaseDrawing {
    constructor() {
        super('text');
        this.text = "Double click to edit";
    }

    draw(ctx, transform) {
        const x = transform.barToX(this.startBar);
        const y = transform.priceToY(this.startPrice);

        ctx.fillStyle = this.style.color;
        ctx.font = this.style.font;
        ctx.fillText(this.text, x, y);
    }

    hitTest(x, y, transform) {
        const textX = transform.barToX(this.startBar);
        const textY = transform.priceToY(this.startPrice);
        return x >= textX && x <= textX + 100 && y >= textY - 12 && y <= textY + 4;
    }

    getHandles(transform) {
        return [
            { id: 'start', x: transform.barToX(this.startBar), y: transform.priceToY(this.startPrice), radius: 5 }
        ];
    }

    serialize() {
        const data = super.serialize();
        data.text = this.text;
        return data;
    }

    deserialize(data) {
        super.deserialize(data);
        this.text = data.text || this.text;
    }
}

class ArrowPlugin extends BaseDrawing {
    constructor() { super('arrow'); }

    draw(ctx, transform) {
        const x1 = transform.barToX(this.startBar);
        const y1 = transform.priceToY(this.startPrice);
        const x2 = transform.barToX(this.endBar);
        const y2 = transform.priceToY(this.endPrice);

        ctx.strokeStyle = this.style.color;
        ctx.lineWidth = this.style.width;
        ctx.fillStyle = this.style.color;

        ctx.beginPath();
        ctx.moveTo(x1, y1);
        ctx.lineTo(x2, y2);
        ctx.stroke();

        const angle = Math.atan2(y2 - y1, x2 - x1);
        ctx.beginPath();
        ctx.moveTo(x2, y2);
        ctx.lineTo(x2 - 12 * Math.cos(angle - Math.PI / 6), y2 - 12 * Math.sin(angle - Math.PI / 6));
        ctx.lineTo(x2 - 12 * Math.cos(angle + Math.PI / 6), y2 - 12 * Math.sin(angle + Math.PI / 6));
        ctx.closePath();
        ctx.fill();
    }

    hitTest(x, y, transform) {
        const x1 = transform.barToX(this.startBar);
        const y1 = transform.priceToY(this.startPrice);
        const x2 = transform.barToX(this.endBar);
        const y2 = transform.priceToY(this.endPrice);

        const l2 = Math.pow(x2 - x1, 2) + Math.pow(y2 - y1, 2);
        if (l2 === 0) return Math.sqrt(Math.pow(x - x1, 2) + Math.pow(y - y1, 2)) < 6;
        let t = ((x - x1) * (x2 - x1) + (y - y1) * (y2 - y1)) / l2;
        t = Math.max(0, Math.min(1, t));
        const dist = Math.sqrt(Math.pow(x - (x1 + t * (x2 - x1)), 2) + Math.pow(y - (y1 + t * (y2 - y1)), 2));
        return dist < 6;
    }

    getHandles(transform) {
        return [
            { id: 'start', x: transform.barToX(this.startBar), y: transform.priceToY(this.startPrice), radius: 5 },
            { id: 'end', x: transform.barToX(this.endBar), y: transform.priceToY(this.endPrice), radius: 5 }
        ];
    }
}

class RiskRewardPlugin extends BaseDrawing {
    constructor() {
        super('risk_reward');
        this.stopPrice = 0;
        this.positionSide = 'LONG';
        this.style = {
            targetColor: 'rgba(16, 185, 129, 0.22)',
            targetBorder: '#10b981',
            stopColor: 'rgba(244, 63, 94, 0.22)',
            stopBorder: '#f43f5e',
            entryColor: '#f8fafc',
            lineWidth: 1.5
        };
    }

    initialize(barIndex, price) {
        this.startBar = barIndex;
        this.startPrice = price;
        this.endBar = barIndex + 16;
        // Default: 1.5% target, 0.75% stop (2:1 R:R Long)
        this.endPrice = price * 1.006;
        this.stopPrice = price * 0.997;
        this.positionSide = (this.endPrice >= this.startPrice) ? 'LONG' : 'SHORT';
    }

    draw(ctx, transform) {
        const x1 = transform.barToX(this.startBar);
        const x2 = transform.barToX(this.endBar);
        const yEntry = transform.priceToY(this.startPrice);
        const yTarget = transform.priceToY(this.endPrice);
        const yStop = transform.priceToY(this.stopPrice);

        const left = Math.min(x1, x2);
        const width = Math.max(24, Math.abs(x2 - x1));

        // Draw Target Zone (Profit)
        const targetTop = Math.min(yEntry, yTarget);
        const targetH = Math.max(2, Math.abs(yTarget - yEntry));
        ctx.fillStyle = this.style.targetColor;
        ctx.fillRect(left, targetTop, width, targetH);
        ctx.strokeStyle = this.style.targetBorder;
        ctx.lineWidth = 1.0;
        ctx.strokeRect(left, targetTop, width, targetH);

        // Draw Stop Zone (Risk)
        const stopTop = Math.min(yEntry, yStop);
        const stopH = Math.max(2, Math.abs(yStop - yEntry));
        ctx.fillStyle = this.style.stopColor;
        ctx.fillRect(left, stopTop, width, stopH);
        ctx.strokeStyle = this.style.stopBorder;
        ctx.lineWidth = 1.0;
        ctx.strokeRect(left, stopTop, width, stopH);

        // Draw Entry Level Line (Dashed)
        ctx.strokeStyle = this.style.entryColor;
        ctx.lineWidth = 1.5;
        ctx.setLineDash([4, 3]);
        ctx.beginPath();
        ctx.moveTo(left, yEntry);
        ctx.lineTo(left + width, yEntry);
        ctx.stroke();
        ctx.setLineDash([]);

        // Calculate Risk / Reward metrics
        const risk = Math.abs(this.startPrice - this.stopPrice);
        const reward = Math.abs(this.endPrice - this.startPrice);
        const rr = risk > 0 ? (reward / risk) : 0;
        const side = (this.endPrice >= this.startPrice) ? 'LONG' : 'SHORT';

        // Check Execution Refusal Gate
        let gatePass = true;
        let gateReason = 'PASS';
        if (typeof transform.checkTradeRefusalGate === 'function') {
            const check = transform.checkTradeRefusalGate(this.startPrice, this.stopPrice, this.endPrice, side);
            gatePass = check.passed;
            gateReason = check.reason;
        } else if (rr < 1.0) {
            gatePass = false;
            gateReason = 'R:R < 1.0';
        }

        // Draw HUD overlay card at target header
        ctx.font = '600 9.5px "JetBrains Mono", monospace';
        const cardY = targetTop - 4;
        const cardText = `${side} | R:R ${rr.toFixed(2)} | GATE: ${gatePass ? 'PASS' : 'REFUSED (' + gateReason + ')'}`;
        const cardW = ctx.measureText(cardText).width + 12;

        ctx.fillStyle = gatePass ? 'rgba(6, 78, 59, 0.90)' : 'rgba(136, 19, 55, 0.90)';
        ctx.strokeStyle = gatePass ? '#10b981' : '#f43f5e';
        ctx.lineWidth = 1.0;
        ctx.beginPath();
        if (ctx.roundRect) ctx.roundRect(left, cardY - 14, cardW, 16, 3);
        else ctx.rect(left, cardY - 14, cardW, 16);
        ctx.fill();
        ctx.stroke();

        ctx.fillStyle = '#ffffff';
        ctx.textAlign = 'left';
        ctx.textBaseline = 'middle';
        ctx.fillText(cardText, left + 6, cardY - 6);
    }

    hitTest(x, y, transform) {
        const x1 = transform.barToX(this.startBar);
        const x2 = transform.barToX(this.endBar);
        const yEntry = transform.priceToY(this.startPrice);
        const yTarget = transform.priceToY(this.endPrice);
        const yStop = transform.priceToY(this.stopPrice);

        const minX = Math.min(x1, x2) - 5;
        const maxX = Math.max(x1, x2) + 5;
        const minY = Math.min(yEntry, yTarget, yStop) - 5;
        const maxY = Math.max(yEntry, yTarget, yStop) + 5;

        return x >= minX && x <= maxX && y >= minY && y <= maxY;
    }

    getHandles(transform) {
        const x1 = transform.barToX(this.startBar);
        const x2 = transform.barToX(this.endBar);
        const yEntry = transform.priceToY(this.startPrice);
        const yTarget = transform.priceToY(this.endPrice);
        const yStop = transform.priceToY(this.stopPrice);

        return [
            { id: 'entry', x: x1, y: yEntry, radius: 5 },
            { id: 'target', x: x2, y: yTarget, radius: 5 },
            { id: 'stop', x: x2, y: yStop, radius: 5 }
        ];
    }

    resize(handleId, barIndex, price) {
        if (handleId === 'entry') {
            this.startBar = barIndex;
            this.startPrice = price;
        } else if (handleId === 'target') {
            this.endBar = barIndex;
            this.endPrice = price;
        } else if (handleId === 'stop') {
            this.endBar = barIndex;
            this.stopPrice = price;
        }
    }

    serialize() {
        return {
            type: this.type,
            startBar: this.startBar,
            startPrice: this.startPrice,
            endBar: this.endBar,
            endPrice: this.endPrice,
            stopPrice: this.stopPrice,
            positionSide: this.positionSide
        };
    }

    deserialize(data) {
        this.startBar = data.startBar;
        this.startPrice = data.startPrice;
        this.endBar = data.endBar;
        this.endPrice = data.endPrice;
        this.stopPrice = data.stopPrice || (data.startPrice * 0.997);
        this.positionSide = data.positionSide || 'LONG';
    }
}

// --- 4. DRAWINGS SNAPPING ENGINE ---
class SnappingEngine {
    constructor() {
        this.enabled = true;
    }
    snap(barIndex, price, bars) {
        if (!this.enabled || !bars || bars.length === 0) {
            return { barIndex, price };
        }
        const idx = Math.max(0, Math.min(bars.length - 1, Math.round(barIndex)));
        const bar = bars[idx];
        const candidates = [bar.open, bar.high, bar.low, bar.close];
        let closestPrice = price;
        let minDist = Infinity;
        
        candidates.forEach(cand => {
            const dist = Math.abs(price - cand);
            if (dist < minDist) {
                minDist = dist;
                closestPrice = cand;
            }
        });
        
        return { barIndex: idx, price: closestPrice };
    }
}

// --- 5. DRAWING MANAGER ---
class DrawingManager {
    constructor() {
        this.drawings = [];
        this.selectedDrawing = null;
        this.clipboard = null;
        this.commandStack = new CommandStack();
        this.snapping = new SnappingEngine();

        this.registry = {
            'trendline': TrendLinePlugin,
            'horizline': HorizontalLinePlugin,
            'vertline': VerticalLinePlugin,
            'rectangle': RectanglePlugin,
            'text': TextPlugin,
            'arrow': ArrowPlugin,
            'risk_reward': RiskRewardPlugin,
            'riskreward': RiskRewardPlugin,
            'long_position': RiskRewardPlugin,
            'short_position': RiskRewardPlugin
        };
    }

    createDrawing(type) {
        const factory = this.registry[type];
        if (!factory) return null;
        return new factory();
    }

    select(drawing) {
        this.drawings.forEach(d => d.isSelected = false);
        this.selectedDrawing = drawing;
        if (drawing) {
            drawing.isSelected = true;
        }
    }

    copy() {
        if (this.selectedDrawing) {
            this.clipboard = this.selectedDrawing.serialize();
        }
    }

    paste() {
        if (!this.clipboard) return null;
        const factory = this.registry[this.clipboard.type];
        if (!factory) return null;
        const clone = new factory();
        clone.deserialize(this.clipboard);
        clone.startBar += 2;
        clone.endBar += 2;

        this.commandStack.execute(new AddDrawingCommand(this, clone));
        this.select(clone);
        return clone;
    }
}


// --- 6. INDICATORS BASE & PLUGINS SUBSYSTEM ---

class BaseIndicator {
    constructor(type) {
        this.id = Math.random().toString(36).substring(2, 9);
        this.type = type;
        this.inputs = { source: 'close' };
        this.outputs = {};
        this.style = {
            color: '#38bdf8',
            width: 1.5,
            lineStyle: 'solid',
            pane: 'overlay' // 'overlay' | 'subpane'
        };

        this.visible = true;

        // Standard Lifecycle status states
        this.isWarm = false;
        this.barsCalculated = 0;
        this.requiredHistory = 10;
        this.status = 'Initializing';
    }

    initialize(bars) {
        this.reset();
        this.calculate(bars);
        this.status = 'Ready';
    }

    calculate(bars) {
        this.isWarm = false;
        this.barsCalculated = 0;
    }

    update(barIndex, bars) {
        this.barsCalculated = barIndex + 1;
    }

    reset() {
        this.outputs = {};
        this.isWarm = false;
        this.barsCalculated = 0;
    }

    serialize() {
        return {
            id: this.id,
            type: this.type,
            inputs: { ...this.inputs },
            style: { ...this.style },
            visible: this.visible !== false
        };
    }

    deserialize(data) {
        this.id = data.id || this.id;
        this.inputs = { ...this.inputs, ...data.inputs };
        this.style = { ...this.style, ...data.style };
        this.visible = data.visible !== false;
    }

    clone() {
        const copy = new this.constructor();
        copy.deserialize(this.serialize());
        return copy;
    }

    dispose() {}
}

class SMAPlugin extends BaseIndicator {
    constructor() {
        super('sma');
        this.inputs.period = 9;
        this.style.color = '#3b82f6';
        this.style.pane = 'overlay';
        this.requiredHistory = 9;
    }

    calculate(bars) {
        this.outputs.value = new Array(bars.length).fill(null);
        const period = this.inputs.period;
        const source = this.inputs.source;

        let sum = 0.0;
        for (let i = 0; i < bars.length; i++) {
            sum += getSeriesValue(bars[i], source);
            if (i >= period - 1) {
                if (i >= period) {
                    sum -= getSeriesValue(bars[i - period], source);
                }
                this.outputs.value[i] = sum / period;
            }
        }
        this.isWarm = bars.length >= period;
        this.barsCalculated = bars.length;
    }

    update(barIndex, bars) {
        const period = this.inputs.period;
        const source = this.inputs.source;

        if (barIndex < period - 1) {
            this.outputs.value[barIndex] = null;
            return;
        }

        let sum = 0.0;
        for (let i = barIndex - period + 1; i <= barIndex; i++) {
            sum += getSeriesValue(bars[i], source);
        }
        this.outputs.value[barIndex] = sum / period;
        this.isWarm = true;
        this.barsCalculated = Math.max(this.barsCalculated, barIndex + 1);
    }
}

class EMAPlugin extends BaseIndicator {
    constructor() {
        super('ema');
        this.inputs.period = 9;
        this.style.color = '#f59e0b';
        this.style.pane = 'overlay';
        this.requiredHistory = 9;
    }

    calculate(bars) {
        this.outputs.value = new Array(bars.length).fill(null);
        const period = this.inputs.period;
        const source = this.inputs.source;
        const alpha = 2.0 / (period + 1.0);

        if (bars.length < period) return;

        // Start with SMA as seed
        let sum = 0.0;
        for (let i = 0; i < period; i++) {
            sum += getSeriesValue(bars[i], source);
        }
        this.outputs.value[period - 1] = sum / period;

        for (let i = period; i < bars.length; i++) {
            const val = getSeriesValue(bars[i], source);
            this.outputs.value[i] = val * alpha + this.outputs.value[i - 1] * (1.0 - alpha);
        }
        this.isWarm = true;
        this.barsCalculated = bars.length;
    }

    update(barIndex, bars) {
        const period = this.inputs.period;
        const source = this.inputs.source;
        const alpha = 2.0 / (period + 1.0);

        if (barIndex < period - 1) {
            this.outputs.value[barIndex] = null;
            return;
        }
        if (barIndex === period - 1) {
            let sum = 0.0;
            for (let i = 0; i <= barIndex; i++) {
                sum += getSeriesValue(bars[i], source);
            }
            this.outputs.value[barIndex] = sum / period;
            return;
        }

        const prevVal = this.outputs.value[barIndex - 1];
        if (prevVal !== null && prevVal !== undefined) {
            const val = getSeriesValue(bars[barIndex], source);
            this.outputs.value[barIndex] = val * alpha + prevVal * (1.0 - alpha);
        }
        this.isWarm = true;
        this.barsCalculated = Math.max(this.barsCalculated, barIndex + 1);
    }
}

class VolumePlugin extends BaseIndicator {
    constructor() {
        super('volume');
        this.style.color = '#64748b';
        this.style.pane = 'subpane';
        this.requiredHistory = 1;
    }

    calculate(bars) {
        this.outputs.value = new Array(bars.length).fill(null);
        for (let i = 0; i < bars.length; i++) {
            this.outputs.value[i] = bars[i].volume || 0;
        }
        this.isWarm = true;
        this.barsCalculated = bars.length;
    }

    update(barIndex, bars) {
        this.outputs.value[barIndex] = bars[barIndex].volume || 0;
        this.isWarm = true;
        this.barsCalculated = Math.max(this.barsCalculated, barIndex + 1);
    }
}

class VWAPPlugin extends BaseIndicator {
    constructor() {
        super('vwap');
        this.style.color = '#10b981';
        this.style.pane = 'overlay';
        this.requiredHistory = 1;
    }

    calculate(bars) {
        this.outputs.value = new Array(bars.length).fill(null);
        let sumPV = 0.0;
        let sumV = 0.0;

        for (let i = 0; i < bars.length; i++) {
            const bar = bars[i];
            const tp = (bar.high + bar.low + bar.close) / 3.0;
            const v = bar.volume || 1;
            sumPV += tp * v;
            sumV += v;
            this.outputs.value[i] = sumPV / sumV;
        }
        this.isWarm = true;
        this.barsCalculated = bars.length;
    }

    update(barIndex, bars) {
        let sumPV = 0.0;
        let sumV = 0.0;
        for (let i = 0; i <= barIndex; i++) {
            const bar = bars[i];
            const tp = (bar.high + bar.low + bar.close) / 3.0;
            const v = bar.volume || 1;
            sumPV += tp * v;
            sumV += v;
        }
        this.outputs.value[barIndex] = sumPV / sumV;
        this.isWarm = true;
        this.barsCalculated = Math.max(this.barsCalculated, barIndex + 1);
    }
}

class RSIPlugin extends BaseIndicator {
    constructor() {
        super('rsi');
        this.inputs.period = 14;
        this.style.color = '#f43f5e';
        this.style.pane = 'subpane';
        this.requiredHistory = 15;
    }

    calculate(bars) {
        this.outputs.value = new Array(bars.length).fill(null);
        const period = this.inputs.period;
        const source = this.inputs.source;

        if (bars.length <= period) return;

        let avgGain = 0;
        let avgLoss = 0;

        // First interval calculation
        for (let i = 1; i <= period; i++) {
            const diff = getSeriesValue(bars[i], source) - getSeriesValue(bars[i - 1], source);
            if (diff > 0) avgGain += diff;
            else avgLoss -= diff;
        }
        avgGain /= period;
        avgLoss /= period;

        this.outputs.value[period] = avgLoss === 0 ? 100 : 100 - 100 / (1 + avgGain / avgLoss);

        for (let i = period + 1; i < bars.length; i++) {
            const diff = getSeriesValue(bars[i], source) - getSeriesValue(bars[i - 1], source);
            const gain = diff > 0 ? diff : 0;
            const loss = diff < 0 ? -diff : 0;

            avgGain = (avgGain * (period - 1) + gain) / period;
            avgLoss = (avgLoss * (period - 1) + loss) / period;

            this.outputs.value[i] = avgLoss === 0 ? 100 : 100 - 100 / (1 + avgGain / avgLoss);
        }
        this.isWarm = true;
        this.barsCalculated = bars.length;
    }

    update(barIndex, bars) {
        const period = this.inputs.period;
        const source = this.inputs.source;

        if (barIndex <= period) {
            this.outputs.value[barIndex] = null;
            return;
        }

        // Full iteration is safest for Wilder's smoothed values dynamically updated
        let avgGain = 0;
        let avgLoss = 0;

        for (let i = 1; i <= period; i++) {
            const diff = getSeriesValue(bars[i], source) - getSeriesValue(bars[i - 1], source);
            if (diff > 0) avgGain += diff;
            else avgLoss -= diff;
        }
        avgGain /= period;
        avgLoss /= period;

        for (let i = period + 1; i <= barIndex; i++) {
            const diff = getSeriesValue(bars[i], source) - getSeriesValue(bars[i - 1], source);
            const gain = diff > 0 ? diff : 0;
            const loss = diff < 0 ? -diff : 0;
            avgGain = (avgGain * (period - 1) + gain) / period;
            avgLoss = (avgLoss * (period - 1) + loss) / period;
        }

        this.outputs.value[barIndex] = avgLoss === 0 ? 100 : 100 - 100 / (1 + avgGain / avgLoss);
        this.isWarm = true;
        this.barsCalculated = Math.max(this.barsCalculated, barIndex + 1);
    }
}

class MACDPlugin extends BaseIndicator {
    constructor() {
        super('macd');
        this.inputs.fastPeriod = 12;
        this.inputs.slowPeriod = 26;
        this.inputs.signalPeriod = 9;
        this.style.color = '#38bdf8';
        this.style.pane = 'subpane';
        this.requiredHistory = 35;
    }

    calculate(bars) {
        this.outputs.macd = new Array(bars.length).fill(null);
        this.outputs.signal = new Array(bars.length).fill(null);
        this.outputs.histogram = new Array(bars.length).fill(null);

        const fastPeriod = this.inputs.fastPeriod;
        const slowPeriod = this.inputs.slowPeriod;
        const signalPeriod = this.inputs.signalPeriod;
        const source = this.inputs.source;

        // Calculate Fast EMA and Slow EMA series
        const emaFast = new Array(bars.length).fill(null);
        const emaSlow = new Array(bars.length).fill(null);

        const alphaFast = 2.0 / (fastPeriod + 1.0);
        const alphaSlow = 2.0 / (slowPeriod + 1.0);
        const alphaSignal = 2.0 / (signalPeriod + 1.0);

        // Fast EMA recalculation
        if (bars.length >= fastPeriod) {
            let sum = 0; for (let i = 0; i < fastPeriod; i++) sum += getSeriesValue(bars[i], source);
            emaFast[fastPeriod - 1] = sum / fastPeriod;
            for (let i = fastPeriod; i < bars.length; i++) {
                emaFast[i] = getSeriesValue(bars[i], source) * alphaFast + emaFast[i - 1] * (1.0 - alphaFast);
            }
        }

        // Slow EMA recalculation
        if (bars.length >= slowPeriod) {
            let sum = 0; for (let i = 0; i < slowPeriod; i++) sum += getSeriesValue(bars[i], source);
            emaSlow[slowPeriod - 1] = sum / slowPeriod;
            for (let i = slowPeriod; i < bars.length; i++) {
                emaSlow[i] = getSeriesValue(bars[i], source) * alphaSlow + emaSlow[i - 1] * (1.0 - alphaSlow);
            }
        }

        // MACD Line
        for (let i = slowPeriod - 1; i < bars.length; i++) {
            if (emaFast[i] !== null && emaSlow[i] !== null) {
                this.outputs.macd[i] = emaFast[i] - emaSlow[i];
            }
        }

        // Signal Line (EMA of MACD Line)
        let macdStartIdx = slowPeriod - 1;
        let signalSeedIndex = macdStartIdx + signalPeriod - 1;

        if (bars.length >= signalSeedIndex + 1) {
            let sum = 0;
            for (let i = macdStartIdx; i <= signalSeedIndex; i++) {
                sum += this.outputs.macd[i] || 0;
            }
            this.outputs.signal[signalSeedIndex] = sum / signalPeriod;

            for (let i = signalSeedIndex + 1; i < bars.length; i++) {
                const macdVal = this.outputs.macd[i];
                if (macdVal !== null) {
                    this.outputs.signal[i] = macdVal * alphaSignal + (this.outputs.signal[i - 1] || 0) * (1.0 - alphaSignal);
                }
            }
        }

        // Histogram
        for (let i = signalSeedIndex; i < bars.length; i++) {
            if (this.outputs.macd[i] !== null && this.outputs.signal[i] !== null) {
                this.outputs.histogram[i] = this.outputs.macd[i] - this.outputs.signal[i];
            }
        }

        this.isWarm = bars.length >= signalSeedIndex + 1;
        this.barsCalculated = bars.length;
    }

    update(barIndex, bars) {
        // Safe recalculate for signal smoothing dependencies
        this.calculate(bars);
    }
}


class EDLPlugin extends BaseIndicator {
    constructor() {
        super('edl');
        this.style.color = '#3b82f6';
        this.style.pane = 'subpane';
        this.requiredHistory = 30;
        this.inputs.threshold = 0.5;
    }

    calculate(bars) {
        const n = bars.length;
        this.outputs.u = new Array(n).fill(null);
        this.outputs.expansion = new Array(n).fill(null);
        for (let i = 0; i < n; i++) {
            const b = bars[i];
            if (b && typeof b.epistemic_u === 'number') {
                this.outputs.u[i] = Math.min(1, Math.max(0, b.epistemic_u));
            } else if (b && typeof b.uncertainty === 'number') {
                this.outputs.u[i] = Math.min(1, Math.max(0, b.uncertainty));
            } else if (b) {
                // Compute feature-based uncertainty fallback from bar metrics
                const body = Math.abs(b.close - b.open);
                const range = Math.max(1e-5, b.high - b.low);
                const wickRatio = 1.0 - (body / range);
                this.outputs.u[i] = Math.min(0.95, Math.max(0.12, 0.20 + 0.55 * wickRatio));
            }
            if (b && typeof b.vol_expansion_prob === 'number') {
                this.outputs.expansion[i] = Math.min(1, Math.max(0, b.vol_expansion_prob));
            } else if (b && b.beliefs && typeof b.beliefs.HIGH_VOLATILITY === 'number') {
                this.outputs.expansion[i] = Math.min(1, Math.max(0, b.beliefs.HIGH_VOLATILITY));
            } else if (b && typeof b.vol_expansion === 'number') {
                this.outputs.expansion[i] = Math.min(1, Math.max(0, b.vol_expansion));
            } else if (b) {
                const body = Math.abs(b.close - b.open);
                const range = Math.max(1e-5, b.high - b.low);
                this.outputs.expansion[i] = Math.min(0.90, Math.max(0.10, body / range));
            }
        }
        this.isWarm = n >= this.requiredHistory;
        this.barsCalculated = n;
    }

    update(barIndex, bars) {
        if (!bars[barIndex]) return;
        if (!this.outputs.u) this.outputs.u = new Array(bars.length).fill(null);
        if (!this.outputs.expansion) this.outputs.expansion = new Array(bars.length).fill(null);
        const b = bars[barIndex];
        // Ensure arrays are sized
        if (this.outputs.u.length <= barIndex) {
            const oldLen = this.outputs.u.length;
            this.outputs.u.length = bars.length;
            this.outputs.expansion.length = bars.length;
            for (let i = oldLen; i < bars.length; i++) {
                if (this.outputs.u[i] === undefined) this.outputs.u[i] = null;
                if (this.outputs.expansion[i] === undefined) this.outputs.expansion[i] = null;
            }
        }
        if (typeof b.epistemic_u === 'number') {
            this.outputs.u[barIndex] = Math.min(1, Math.max(0, b.epistemic_u));
        } else if (typeof b.uncertainty === 'number') {
            this.outputs.u[barIndex] = Math.min(1, Math.max(0, b.uncertainty));
        }
        if (typeof b.vol_expansion_prob === 'number') {
            this.outputs.expansion[barIndex] = Math.min(1, Math.max(0, b.vol_expansion_prob));
        } else if (b.beliefs && typeof b.beliefs.HIGH_VOLATILITY === 'number') {
            this.outputs.expansion[barIndex] = Math.min(1, Math.max(0, b.beliefs.HIGH_VOLATILITY));
        } else if (typeof b.vol_expansion === 'number') {
            this.outputs.expansion[barIndex] = Math.min(1, Math.max(0, b.vol_expansion));
        }
        this.isWarm = bars.length >= this.requiredHistory;
        this.barsCalculated = Math.max(this.barsCalculated, barIndex + 1);
    }

    // External injection for live/replay telemetry (bar-by-bar)
    setEDLData(barIndex, u, volProb) {
        if (!this.outputs.u) this.outputs.u = [];
        if (!this.outputs.expansion) this.outputs.expansion = [];
        this.outputs.u[barIndex] = (typeof u === 'number') ? Math.min(1, Math.max(0, u)) : null;
        this.outputs.expansion[barIndex] = (typeof volProb === 'number') ? Math.min(1, Math.max(0, volProb)) : null;
        this.isWarm = true;
        this.barsCalculated = Math.max(this.barsCalculated, barIndex + 1);
    }
}

class CVDPlugin extends BaseIndicator {
    constructor() {
        super('cvd');
        this.style.color = '#38bdf8';
        this.style.pane = 'subpane';
        this.requiredHistory = 1;
        this.divergences = []; // [{ barIndex, type: 'trap_sellers'|'trap_buyers', price, cvd }]
    }

    calculate(bars) {
        this.outputs.value = new Array(bars.length).fill(null);
        this.divergences = [];
        let cum = 0;

        for (let i = 0; i < bars.length; i++) {
            const bar = bars[i];
            const d = (bar.delta != null) ? bar.delta : ((bar.close >= bar.open ? 1 : -1) * (bar.volume || 10) * 0.35);
            cum += d;
            this.outputs.value[i] = cum;

            // Trapped Trader Absorption Divergence detection (window = 3 bars)
            if (i >= 2) {
                const prevBar = bars[i - 1];
                const prevCvd = this.outputs.value[i - 1];
                const curCvd = cum;

                // 1. Bear Trap (Bullish Absorption Divergence):
                // Price makes a lower low, but CVD made a higher low (aggressive sellers absorbed by passive limit bids)
                if (bar.low < prevBar.low && curCvd > prevCvd) {
                    this.divergences.push({
                        barIndex: i,
                        type: 'trap_sellers',
                        price: bar.low,
                        cvd: curCvd
                    });
                }
                // 2. Bull Trap (Bearish Absorption Divergence):
                // Price makes a higher high, but CVD made a lower high (aggressive buyers absorbed by passive limit asks)
                else if (bar.high > prevBar.high && curCvd < prevCvd) {
                    this.divergences.push({
                        barIndex: i,
                        type: 'trap_buyers',
                        price: bar.high,
                        cvd: curCvd
                    });
                }
            }
        }
        this.isWarm = true;
        this.barsCalculated = bars.length;
    }

    update(barIndex, bars) {
        if (!bars || !bars[barIndex]) return;
        if (!this.outputs.value) this.outputs.value = new Array(bars.length).fill(null);
        if (this.outputs.value.length < bars.length) {
            this.outputs.value.length = bars.length;
        }

        const prevCum = (barIndex > 0 && this.outputs.value[barIndex - 1] != null) ? this.outputs.value[barIndex - 1] : 0;
        const bar = bars[barIndex];
        const d = (bar.delta != null) ? bar.delta : ((bar.close >= bar.open ? 1 : -1) * (bar.volume || 10) * 0.35);
        this.outputs.value[barIndex] = prevCum + d;

        // Re-evaluate divergence on this bar
        this.divergences = this.divergences.filter(dv => dv.barIndex < barIndex);
        if (barIndex >= 2) {
            const prevBar = bars[barIndex - 1];
            const prevCvd = this.outputs.value[barIndex - 1];
            const curCvd = this.outputs.value[barIndex];

            if (bar.low < prevBar.low && curCvd > prevCvd) {
                this.divergences.push({
                    barIndex: barIndex,
                    type: 'trap_sellers',
                    price: bar.low,
                    cvd: curCvd
                });
            } else if (bar.high > prevBar.high && curCvd < prevCvd) {
                this.divergences.push({
                    barIndex: barIndex,
                    type: 'trap_buyers',
                    price: bar.high,
                    cvd: curCvd
                });
            }
        }

        this.isWarm = true;
        this.barsCalculated = Math.max(this.barsCalculated, barIndex + 1);
    }
}

// --- 7. INDICATOR MANAGER ---
class IndicatorManager {
    constructor() {
        this.indicators = [];
        this.registry = {
            'sma': SMAPlugin,
            'ema': EMAPlugin,
            'volume': VolumePlugin,
            'vwap': VWAPPlugin,
            'rsi': RSIPlugin,
            'macd': MACDPlugin,
            'edl': EDLPlugin,
            'cvd': CVDPlugin
        };
    }

    addIndicator(type, inputs = {}) {
        const factory = this.registry[type];
        if (!factory) return null;
        const ind = new factory();
        ind.deserialize({ inputs });
        this.indicators.push(ind);
        return ind;
    }

    removeIndicator(id) {
        this.indicators = this.indicators.filter(i => i.id !== id);
    }

    calculateAll(bars) {
        this.indicators.forEach(ind => {
            ind.initialize(bars);
        });
    }

    updateAll(barIndex, bars) {
        this.indicators.forEach(ind => {
            ind.update(barIndex, bars);
        });
    }

    serialize() {
        return this.indicators.map(i => i.serialize());
    }

    deserialize(dataList) {
        this.indicators = [];
        dataList.forEach(data => {
            const factory = this.registry[data.type];
            if (factory) {
                const ind = new factory();
                ind.deserialize(data);
                this.indicators.push(ind);
            }
        });
    }
}


// --- 8. MAIN APEX TERMINAL CHART ENGINE ---
class OrderFlowChart {
    constructor(canvasId) {
        this.canvas = typeof canvasId === 'string' ? document.getElementById(canvasId) : canvasId;
        if (!this.canvas) return;

        // Prevent duplicate instances / zombie animation loops on the same canvas element
        if (this.canvas._chartInstance && typeof this.canvas._chartInstance.destroy === 'function') {
            this.canvas._chartInstance.destroy();
        }
        this.canvas._chartInstance = this;

        this.ctx = this.canvas.getContext('2d');

        // Viewport dictionary
        this.viewport = {
            centerBarIndex: 0,
            centerPrice: 1.0850,
            pixelsPerBar: 16.0,
            pixelsPerPrice: 10000.0,
            chartWidth: 800,
            chartHeight: 450,
            visibleStartTime: 0,
            visibleEndTime: 0,
            minVisiblePrice: 0.0,
            maxVisiblePrice: 0.0,
            autoScale: true,
            manualScale: false,
            logarithmicScale: false,
            rightAxisWidth: 65,
            bottomAxisHeight: 25,
            futureMargin: 4
        };

        this.symbol = 'EURUSD';
        this.timeframe = '1m';
        this.chartType = 'candles'; // Default TradingView chart type
        const _savedSym = (typeof localStorage !== 'undefined') ? localStorage.getItem('trustledger_active_symbol') : null;
        const _savedTf = (typeof localStorage !== 'undefined') ? localStorage.getItem('trustledger_active_timeframe') : null;
        const _savedType = (typeof localStorage !== 'undefined') ? localStorage.getItem('trustledger_active_chart_type') : null;

        this.symbol = _savedSym || 'EURUSD';
        let initialSym = _savedSym || 'BTCUSDT';
        if (initialSym) {
            const s = initialSym.toUpperCase();
            if (s.includes('BTC') && (s.endsWith('.M') || s.endsWith('.STD') || s === 'BTCUSD')) initialSym = 'BTCUSDT';
            else if (s.includes('ETH') && (s.endsWith('.M') || s.endsWith('.STD') || s === 'ETHUSD')) initialSym = 'ETHUSDT';
            else if (s.includes('SOL') && (s.endsWith('.M') || s.endsWith('.STD') || s === 'SOLUSD')) initialSym = 'SOLUSDT';
        }
        this.symbol = initialSym;
        this.timeframe = _savedTf || '1m';
        this.chartType = _savedType || 'candles'; // Default TradingView chart type
        this._forceFitNext = true;
        this.bars = [];

        // Institutional Footprint & Microstructure State
        const _savedFpMode = (typeof localStorage !== 'undefined') ? localStorage.getItem('trustledger_footprint_mode') : null;
        this.footprintMode = _savedFpMode || 'bid_ask'; // 'bid_ask' | 'delta' | 'volume_profile'
        this.imbalanceRatio = 3.0; // 300% institutional diagonal auction imbalance ratio
        this.minImbalanceVolume = 10;
        this.stackedImbalanceThreshold = 3; // 3 consecutive rungs for stacked imbalance
        this.showBarStats = true; // Bar statistics summary footer table
        this.showStackedZones = false; // Forward-projecting stacked imbalance support/resistance zones (default off to prevent clutter)
        this.showUnfinishedAuctions = false; // Disabled by default to remove noisy UNF tags on every bar
        this.stackedZones = [];

        // Real-Time Liquidity Heatmap State (Bookmap / Depth Matrix)
        const _savedHeatmap = (typeof localStorage !== 'undefined') ? localStorage.getItem('trustledger_heatmap_enabled') : null;
        const _savedPalette = (typeof localStorage !== 'undefined') ? localStorage.getItem('trustledger_heatmap_palette') : null;
        const _savedOpacity = (typeof localStorage !== 'undefined') ? localStorage.getItem('trustledger_heatmap_opacity') : null;
        this.showLiquidityHeatmap = _savedHeatmap === 'true';
        this.heatmapPalette = _savedPalette || 'deepcharts_thermal'; // 'deepcharts_thermal' | 'obsidian_gold' | 'inferno' | 'cyberpunk'
        this.heatmapOpacity = _savedOpacity ? parseFloat(_savedOpacity) : 0.65;
        this.depthRingBuffer = []; // 500-snapshot circular ring buffer

        // Real-Time Trade Volume Bubbles State
        const _savedBubbles = (typeof localStorage !== 'undefined') ? localStorage.getItem('trustledger_bubbles_enabled') : null;
        const _savedMinVol = (typeof localStorage !== 'undefined') ? localStorage.getItem('trustledger_bubbles_minvol') : null;
        const _savedColorMode = (typeof localStorage !== 'undefined') ? localStorage.getItem('trustledger_bubbles_colormode') : null;
        this.showVolumeBubbles = _savedBubbles === 'true';
        this.bubbleMinVol = _savedMinVol ? parseFloat(_savedMinVol) : 50;
        this.bubbleColorMode = _savedColorMode || 'side'; // 'side' | 'delta'

        // CVD Trapped Trader Absorption Alerts
        const _savedAbsorption = (typeof localStorage !== 'undefined') ? localStorage.getItem('trustledger_absorption_enabled') : null;
        this.showAbsorptionAlerts = _savedAbsorption !== 'false'; // default true

        // Visible Range Volume Profile (VRVP) State
        const _savedVRVP = (typeof localStorage !== 'undefined') ? localStorage.getItem('trustledger_vrvp_enabled') : null;
        this.showVRVP = _savedVRVP === 'true';
        this.vrvpWidth = 115;

        // Options Gamma Exposure (GEX) & Flip Ray State
        const _savedGEX = (typeof localStorage !== 'undefined') ? localStorage.getItem('trustledger_gex_enabled') : null;
        this.showGEX = _savedGEX === 'true';
        this.gexFlipPrice = null;
        this.gexRegime = 'NEUTRAL'; // 'POSITIVE' | 'NEGATIVE' | 'NEUTRAL'
        this.gexData = null;
        this.realGexData = null; // Real CME Options OI / GEX data if available

        // Feed Integrity & Gating State (Phase 2 & Stage 1)
        const _savedSynthetic = (typeof localStorage !== 'undefined') ? localStorage.getItem('trustledger_allow_synthetic') : null;
        this.allowSyntheticFallback = _savedSynthetic === 'true'; // Strict default: false in live trading
        this.needsRedraw = true;

        // Stage 1 Telemetry & Performance State
        this.frameTimeMs = 0;
        this.fps = 60;
        this.frameCount = 0;
        this.lastFpsUpdate = (typeof performance !== 'undefined') ? performance.now() : Date.now();
        this.wsPingMs = 4;
        this._heatmapCanvas = null;
        this._heatmapCtx = null;
        this._heatmapKey = null;

        // CompressedTimeScale display map. `this.bars` stays raw (gap bars
        // intact); the display layer collapses gap bars so Friday -> Monday
        // become adjacent on the X-axis. `_displayOfRaw[i]` = display slot of
        // raw bar i (gap bars share the slot of the next valid bar);
        // `_validRaws[s]` = raw index of the valid bar occupying display slot s.
        // Rebuilt lazily whenever the `this.bars` reference changes.
        this._displayOfRaw = [];
        this._validRaws = [];
        this._displayMapRef = null;

        // Replay mode state. replayIndex = last revealed bar index; null = no replay.
        this.replayIndex = null;
        this.replayActive = false;
        this.autoAnchorPrice = true;

        // MT5-Style Order Lines (replay paper trading)
        // Map: ticket (int) -> { ticket, side, entryPrice, tpPrice, slPrice, entryBarIdx, volume, closed, exitPrice, pnl }
        this.replayOrders = new Map();
        this._draggingOrderLine = null;  // { ticket, type: 'tp'|'sl', startY, startPrice }
        this.onOrderLineUpdate = null;   // callback(ticket, {tp, sl}) - set by ReplayController

        // Live MT5 active positions on chart canvas
        this.livePositions = [];

        // Bar reveal animation state (new bar build-in animation on step forward)
        this._revealAnim = null; // { barIdx, startTime, durationMs }
        this._prevReplayIndex = null;

        // Subsystems Setup
        this.drawings = new DrawingManager();
        this.indicators = new IndicatorManager();
        this.activeDrawingTool = 'cursor'; 
        
        // Indicators are OFF by default — enable manually via the Indicators
        // header panel (SMA/EMA/VWAP/Volume/RSI/MACD). Keeps the chart clean
        // until the user asks for a specific overlay or subpane.
        // this.indicators.addIndicator('sma', { period: 9, source: 'close' });
        // this.indicators.addIndicator('rsi', { period: 14, source: 'close' });

        // Interaction States
        this.interactionState = 'Idle'; 
        this.startX = 0;
        this.startY = 0;
        this.startCenterBar = 0;
        this.startCenterPrice = 0.0;
        
        this.draggedHandleId = null;
        this.initialAnchorBar = 0;
        this.initialAnchorPrice = 0;
        this.initialMoveBar = 0;
        this.initialMovePrice = 0;

        // TradingView-style dynamic crosshair.
        // crosshairActive lets the renderer distinguish "mouse inside chart"
        // from the initial (0,0) sentinel so stale lines never linger.
        this.crosshairActive = false;
        this.crosshairX = 0;
        this.crosshairY = 0;

        // TradingView Physics & Kinetic Pan
        this.panVelocityX = 0;
        this.panVelocityY = 0;
        this._panHistory = [];
        this.startPixelsPerPrice = this.viewport.pixelsPerPrice;
        this.startPixelsPerBar = this.viewport.pixelsPerBar;

        this.fetchHistoricalData();
        if (this.showGEX) {
            this.fetchGEXData();
        }
        if (!this._gexInterval) {
            this._gexInterval = setInterval(() => {
                if (this.showGEX && !this.replayActive) {
                    this.fetchGEXData();
                }
            }, 60000);
        }
        this.resizeCanvas();
        this.setupListeners();
        this.initBclWebSocket();
        this.fitToScreen();

        this.animationLoop = this.animationLoop.bind(this);
        requestAnimationFrame(this.animationLoop);
    }

    checkTradeRefusalGate(entryPrice, slPrice, tpPrice, side = 'BUY') {
        const s = side.toUpperCase();
        const risk = Math.abs(entryPrice - slPrice);
        const reward = Math.abs(tpPrice - entryPrice);
        const rr = risk > 0 ? (reward / risk) : 0;

        if (rr < 1.0) {
            return { passed: false, reason: 'R:R < 1.0', metrics: { rr } };
        }

        // Epistemic Uncertainty Gate: u <= 0.50
        const uncertainty = (window.latestRegime && typeof window.latestRegime.uncertainty === 'number')
            ? window.latestRegime.uncertainty
            : 0.12;
        if (uncertainty > 0.50) {
            return { passed: false, reason: `UNCERTAINTY u=${uncertainty.toFixed(2)} > 0.50`, metrics: { rr, uncertainty } };
        }

        // Zero Gamma Flip Ray Gate
        if (this.realGexData && this.realGexData.flipPrice) {
            const flip = this.realGexData.flipPrice;
            if (s === 'BUY' && entryPrice < flip) {
                return { passed: false, reason: `LONG BELOW ZERO GAMMA FLIP (${flip})`, metrics: { rr, flip, uncertainty } };
            }
        }

        return { passed: true, reason: 'APPROVED', metrics: { rr, uncertainty } };
    }

    requestRedraw() {
        this.needsRedraw = true;
    }

    destroy() {
        if (this._rafId) {
            cancelAnimationFrame(this._rafId);
            this._rafId = null;
        }
        if (this._bclSocket) {
            try { this._bclSocket.close(); } catch (e) {}
            this._bclSocket = null;
        }
        if (this._resizeObserver) {
            try { this._resizeObserver.disconnect(); } catch (e) {}
            this._resizeObserver = null;
        }
        if (this._gexInterval) {
            clearInterval(this._gexInterval);
            this._gexInterval = null;
        }
    }

    initBclWebSocket() {
        try {
            if (this._bclSocket && this._bclSocket.readyState === WebSocket.OPEN) {
                // Already open — just re-point the stream to the current instrument.
                this._sendSubscribe();
                return;
            }
            const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
            const host = window.location.hostname || 'localhost';
            const wsUrl = `${protocol}//${host}:8000/ws/ticks`;
            const socket = new WebSocket(wsUrl);
            this._bclSocket = socket;

            socket.onopen = () => {
                // Tell the server which symbol to stream (real MT5 ticks for any symbol)
                try {
                    socket.send(JSON.stringify({ event: 'subscribe', symbol: this.symbol }));
                } catch (e) {}
            };

            socket.onmessage = (event) => {
                try {
                    const tick = JSON.parse(event.data);
                    if (tick && tick.event === 'tick_update') {
                        this.handleBclTick(tick);
                    } else if (tick && tick.event === 'l2_update') {
                        if (!tick.symbol || tick.symbol.toUpperCase() === this.symbol.toUpperCase()) {
                            this.addL2Depth(tick.bids, tick.asks);
                        }
                    }
                } catch (err) {
                    console.warn('Failed to parse WebSocket tick:', err);
                }
            };

            socket.onclose = () => {
                this._bclSocket = null;
                // Don't reconnect while a backtest is active — the chart must
                // not receive live ticks during replay.
                if (window.isBacktestMode && window.isBacktestMode()) return;
                setTimeout(() => this.initBclWebSocket(), 3000);
            };
        } catch (e) {
            console.warn('Bcl WebSocket init failed:', e);
        }
    }

    _sendSubscribe() {
        try {
            if (this._bclSocket && this._bclSocket.readyState === WebSocket.OPEN) {
                this._bclSocket.send(JSON.stringify({ event: 'subscribe', symbol: this.symbol }));
            }
        } catch (e) {}
    }

    getTimeframeMs(tf) {
        const t = (tf || this.timeframe || '1m').toString().toLowerCase().trim();
        if (t.endsWith('t') || t.includes('tick')) return 0;
        if (t.endsWith('r') || t.includes('range')) return 0;

        if (t.endsWith('s')) {
            const sec = parseInt(t, 10);
            return (isNaN(sec) ? 1 : sec) * 1000;
        }
        if (t.endsWith('m') && !t.endsWith('mo')) {
            const min = parseInt(t, 10);
            return (isNaN(min) ? 1 : min) * 60000;
        }
        if (t.endsWith('h')) {
            const hr = parseInt(t, 10);
            return (isNaN(hr) ? 1 : hr) * 3600000;
        }
        if (t.endsWith('d') || t === 'd') {
            const days = parseInt(t, 10);
            return (isNaN(days) ? 1 : days) * 86400000;
        }
        if (t.endsWith('w') || t === 'w') {
            const wks = parseInt(t, 10);
            return (isNaN(wks) ? 1 : wks) * 604800000;
        }
        if (t.endsWith('mo') || (tf && (tf === 'M' || tf === '1M' || tf === '3M' || tf === '6M' || tf === '12M'))) {
            const mos = parseInt(t, 10);
            return (isNaN(mos) ? 1 : mos) * 2592000000;
        }
        if (t.endsWith('y')) {
            const yrs = parseInt(t, 10);
            return (isNaN(yrs) ? 1 : yrs) * 31536000000;
        }
        return 60000;
    }

    getBarCountdownText() {
        if (this.replayActive && this.replayIndex !== null) {
            return 'REPLAY';
        }
        const tf = (this.timeframe || '1m').toString().trim();
        const tfLower = tf.toLowerCase();

        if (tfLower.endsWith('t') || tfLower.includes('tick')) {
            const curBar = this.bars && this.bars.length > 0 ? this.bars[this.bars.length - 1] : null;
            const targetTicks = parseInt(tf, 10) || 10;
            const curTicks = (curBar && curBar._tickCount) ? curBar._tickCount : 0;
            return `${curTicks}/${targetTicks}t`;
        }
        if (tfLower.endsWith('r') || tfLower.includes('range')) {
            return 'RANGE';
        }

        const tfMs = this.getTimeframeMs(tf);
        if (!tfMs || tfMs <= 0) return '';

        const now = Date.now();
        let remainingMs = 0;

        if (this.bars && this.bars.length > 0) {
            const lastBar = this.bars[this.bars.length - 1];
            if (lastBar && lastBar.timestamp) {
                let tsStr = String(lastBar.timestamp).trim().replace(' ', 'T');
                if (!tsStr.endsWith('Z') && !tsStr.includes('+')) tsStr += 'Z';
                const barStart = Date.parse(tsStr);
                if (!isNaN(barStart)) {
                    const barEnd = barStart + tfMs;
                    if (now >= barStart && now < barEnd) {
                        remainingMs = barEnd - now;
                    }
                }
            }
        }

        if (remainingMs <= 0) {
            remainingMs = tfMs - (now % tfMs);
        }

        const totalSeconds = Math.max(0, Math.floor(remainingMs / 1000));

        if (totalSeconds < 3600) {
            const m = Math.floor(totalSeconds / 60);
            const s = totalSeconds % 60;
            return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
        } else if (totalSeconds < 86400) {
            const h = Math.floor(totalSeconds / 3600);
            const m = Math.floor((totalSeconds % 3600) / 60);
            const s = totalSeconds % 60;
            return `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
        } else {
            const d = Math.floor(totalSeconds / 86400);
            const h = Math.floor((totalSeconds % 86400) / 3600);
            const m = Math.floor((totalSeconds % 3600) / 60);
            return `${d}d ${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}`;
        }
    }

    handleBclTick(tick) {
        if (!tick || !this.bars || this.bars.length === 0) return;
        if (tick.symbol && tick.symbol.toUpperCase() !== this.symbol.toUpperCase()) return;

        const price = Number(tick.price || tick.bid);
        if (isNaN(price) || price <= 0) return;

        // Outlier & cross-symbol isolation protection:
        if (this.bars && this.bars.length > 0) {
            const curClose = Number(this.bars[this.bars.length - 1].close);
            if (curClose > 0 && Math.abs(price - curClose) / curClose > 0.25) {
                console.warn(`[Chart] Dropped outlier tick in handleBclTick: ${price} for ${this.symbol} (current close: ${curClose})`);
                return;
            }
        }

        // Never apply live ticks while in Replay mode
        if (this.replayActive) return;
        if (window.isBacktestMode && window.isBacktestMode()) return;

        // Extract accurate tick timestamp (prefer broker sequence epoch ms or UTC timestamp)
        let tickMs = 0;
        if (tick.sequence_id && Number(tick.sequence_id) > 1000000000) {
            tickMs = Number(tick.sequence_id) * 1000;
        } else if (tick.timestamp) {
            let tStr = String(tick.timestamp).trim().replace(' ', 'T');
            if (!tStr.endsWith('Z') && !tStr.includes('+')) tStr += 'Z';
            const p = Date.parse(tStr);
            if (!isNaN(p)) tickMs = p;
        }
        if (!tickMs) tickMs = Date.now();

        const tf = (this.timeframe || '1m').toString().toLowerCase().trim();
        const isTick = tf.endsWith('t') || tf.includes('tick');
        const isRange = tf.endsWith('r') || tf.includes('range');
        const tfMs = this.getTimeframeMs(this.timeframe);

        const lastBar = this.bars[this.bars.length - 1];
        if (!lastBar) return;

        const pad = (n) => String(n).padStart(2, '0');

        if (isTick) {
            const targetTicks = parseInt(tf, 10) || 10;
            lastBar._tickCount = (lastBar._tickCount || 0) + 1;
            if (lastBar._tickCount >= targetTicks) {
                const d = new Date(tickMs);
                const tsStr = `${d.getUTCFullYear()}-${pad(d.getUTCMonth()+1)}-${pad(d.getUTCDate())} ${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}:${pad(d.getUTCSeconds())}`;
                const newBar = {
                    timestamp: tsStr,
                    open: price,
                    high: price,
                    low: price,
                    close: price,
                    volume: Number(tick.size || 1),
                    _tickCount: 1
                };
                this.bars.push(newBar);
                if (this.bars.length > 2000) this.bars.shift();
                this.recalculateIndicators();
            } else {
                lastBar.close = price;
                lastBar.high = Math.max(lastBar.high, price);
                lastBar.low = Math.min(lastBar.low, price);
                lastBar.volume = (lastBar.volume || 0) + Number(tick.size || 1);

                // Maintain footprint profile for live forming candle
                this._ensureBarFootprint(lastBar);
                const rungStep = this._getFootprintRungStep(Number(lastBar.low), Number(lastBar.high));
                const bucket = this._toFootprintBucket(price, rungStep);
                if (!lastBar.footprint[bucket]) {
                    lastBar.footprint[bucket] = { bid: 0, ask: 0 };
                }
                const tradeSize = Number(tick.size) || 1;
                const side = (tick.side || (price >= (lastBar.open || price) ? 'BUY' : 'SELL')).toUpperCase();
                if (side === 'BUY' || side === 'ASK') {
                    lastBar.footprint[bucket].ask += tradeSize;
                } else {
                    lastBar.footprint[bucket].bid += tradeSize;
                }
                lastBar._microstructureDirty = true;
            }
        } else if (isRange) {
            const targetRanges = parseInt(tf, 10) || 10;
            const pipSize = this.symbol.includes('JPY') ? 0.01 : (price > 500 ? 1.0 : 0.0001);
            const targetSpread = targetRanges * pipSize;
            if (Math.abs(price - lastBar.open) >= targetSpread) {
                const d = new Date(tickMs);
                const tsStr = `${d.getUTCFullYear()}-${pad(d.getUTCMonth()+1)}-${pad(d.getUTCDate())} ${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}:${pad(d.getUTCSeconds())}`;
                const newBar = {
                    timestamp: tsStr,
                    open: price,
                    high: price,
                    low: price,
                    close: price,
                    volume: Number(tick.size || 1)
                };
                this.bars.push(newBar);
                if (this.bars.length > 2000) this.bars.shift();
                this.recalculateIndicators();
            } else {
                lastBar.close = price;
                lastBar.high = Math.max(lastBar.high, price);
                lastBar.low = Math.min(lastBar.low, price);
                lastBar.volume = (lastBar.volume || 0) + Number(tick.size || 1);

                // Maintain footprint profile for live forming candle
                this._ensureBarFootprint(lastBar);
                const rungStep = this._getFootprintRungStep(Number(lastBar.low), Number(lastBar.high));
                const bucket = this._toFootprintBucket(price, rungStep);
                if (!lastBar.footprint[bucket]) {
                    lastBar.footprint[bucket] = { bid: 0, ask: 0 };
                }
                const tradeSize = Number(tick.size) || 1;
                const side = (tick.side || (price >= (lastBar.open || price) ? 'BUY' : 'SELL')).toUpperCase();
                if (side === 'BUY' || side === 'ASK') {
                    lastBar.footprint[bucket].ask += tradeSize;
                } else {
                    lastBar.footprint[bucket].bid += tradeSize;
                }
                lastBar._microstructureDirty = true;
            }
        } else if (tfMs > 0) {
            const currentBucketMs = Math.floor(tickMs / tfMs) * tfMs;
            let lastBarMs = 0;
            if (lastBar.timestamp) {
                let tsStr = String(lastBar.timestamp).trim();
                if (/^\d{1,2}:\d{2}(:\d{2})?$/.test(tsStr)) {
                    const today = new Date().toISOString().slice(0, 10);
                    tsStr = `${today}T${tsStr}`;
                }
                tsStr = tsStr.replace(' ', 'T');
                if (!tsStr.endsWith('Z') && !tsStr.includes('+')) tsStr += 'Z';
                const parsed = Date.parse(tsStr);
                if (!isNaN(parsed)) lastBarMs = parsed;
            }

            if (lastBarMs > 0 && currentBucketMs > lastBarMs + (tfMs * 0.8)) {
                if (currentBucketMs > lastBarMs + (tfMs * 1.8)) {
                    if (!this._fetchThrottled) {
                        this._fetchThrottled = true;
                        setTimeout(() => {
                            this._fetchThrottled = false;
                            this.fetchHistoricalData();
                        }, 300);
                    }
                } else {
                    const d = new Date(currentBucketMs);
                    const tsStr = `${d.getUTCFullYear()}-${pad(d.getUTCMonth()+1)}-${pad(d.getUTCDate())} ${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}:00`;
                    const newBar = {
                        timestamp: tsStr,
                        open: price,
                        high: price,
                        low: price,
                        close: price,
                        volume: Number(tick.size || 1)
                    };
                    this.bars.push(newBar);
                    if (this.bars.length > 2000) this.bars.shift();
                    this.recalculateIndicators();
                }
            } else {
                lastBar.close = price;
                lastBar.high = Math.max(lastBar.high, price);
                lastBar.low = Math.min(lastBar.low, price);
                lastBar.volume = (lastBar.volume || 0) + Number(tick.size || 1);

                // Maintain footprint profile for live forming candle
                this._ensureBarFootprint(lastBar);
                const rungStep = this._getFootprintRungStep(Number(lastBar.low), Number(lastBar.high));
                const bucket = this._toFootprintBucket(price, rungStep);
                if (!lastBar.footprint[bucket]) {
                    lastBar.footprint[bucket] = { bid: 0, ask: 0 };
                }
                const tradeSize = Number(tick.size) || 1;
                const side = (tick.side || (price >= (lastBar.open || price) ? 'BUY' : 'SELL')).toUpperCase();
                if (side === 'BUY' || side === 'ASK') {
                    lastBar.footprint[bucket].ask += tradeSize;
                } else {
                    lastBar.footprint[bucket].bid += tradeSize;
                }
                lastBar._microstructureDirty = true;
            }
        }

        // Authoritative Bar reconciliation (self-heals missing ticks/background drops)
        const auth = tick.bar || (tick.bar_open !== undefined ? tick : null);
        if (auth && (auth.bar_open !== undefined || auth.open !== undefined)) {
            const bOpen = Number(auth.bar_open ?? auth.open);
            const bHigh = Number(auth.bar_high ?? auth.high);
            const bLow = Number(auth.bar_low ?? auth.low);
            const bClose = Number(auth.bar_close ?? auth.close);
            const bVol = Number(auth.bar_volume ?? auth.volume);
            if (lastBar.open === undefined || lastBar.open === null || isNaN(lastBar.open)) {
                if (!isNaN(bOpen) && bOpen > 0) lastBar.open = bOpen;
            }
            if (!isNaN(bHigh) && bHigh > 0) lastBar.high = Math.max(lastBar.high, bHigh, price);
            if (!isNaN(bLow) && bLow > 0) lastBar.low = Math.min(lastBar.low, bLow, price);
            if (!isNaN(bClose) && bClose > 0) lastBar.close = bClose;
            if (!isNaN(bVol) && bVol > 0) lastBar.volume = Math.max(lastBar.volume || 0, bVol);
        }

        const priceTag = document.getElementById('header-last-price');
        if (priceTag) priceTag.textContent = price.toFixed(price < 10 ? 5 : 2);

        this.requestRedraw();
    }

    recalculateIndicators() {
        if (this.bars && this.bars.length && this.indicators) {
            this.indicators.calculateAll(this.bars);
        }
    }

    get subpanes() {
        return this.indicators.indicators.filter(i => i.style.pane === 'subpane' && i.visible !== false);
    }

    get subpaneHeight() {
        return 65.0; // Allocates exactly 65px for each subpane
    }

    get mainPlotHeight() {
        const subpaneCount = this.subpanes.length;
        return this.viewport.chartHeight - this.viewport.bottomAxisHeight - (subpaneCount * this.subpaneHeight);
    }

    get plotWidth() {
        return this.viewport.chartWidth - this.viewport.rightAxisWidth;
    }

    get plotHeight() {
        return this.mainPlotHeight;
    }

    // --- CompressedTimeScale (TradingView-style discontinuous time axis) ---
    // Bars are laid out by their position in the *valid* bar sequence, not by
    // wall-clock time. Pathological flat runs (bar.gap) are excluded from the
    // display sequence (zero width), so weekends / missing data / flat fills
    // no longer open giant blank blocks. Raw OHLC and timestamps are untouched.

    _ensureDisplayMap() {
        if (this._displayMapRef === this.bars) return;
        this._displayMapRef = this.bars || null;
        if (!this.bars || this.bars.length === 0) {
            this._displayOfRaw = [];
            this._validRaws = [];
            return;
        }
        const n = this.bars.length;
        const displayOfRaw = new Array(n);
        const validRaws = [];
        let displayCount = 0;
        for (let i = 0; i < n; i++) {
            const bar = this.bars[i];
            displayOfRaw[i] = displayCount;
            if (bar && !bar.gap) {
                validRaws.push(i);
                displayCount++;
            }
        }
        this._displayOfRaw = displayOfRaw;
        this._validRaws = validRaws;
    }

    get validBarCount() {
        this._ensureDisplayMap();
        return this._validRaws.length;
    }

    // Display slot occupied by a raw bar index. Gap bars collapse onto the
    // slot of the next valid bar (never reserve their own width).
    displayIndexOf(rawIndex) {
        this._ensureDisplayMap();
        if (!this.bars || this.bars.length === 0) return 0;
        const i = Math.max(0, Math.min(this.bars.length - 1, Math.round(rawIndex)));
        return this._displayOfRaw[i];
    }

    // Raw index of the valid bar occupying a display slot. Slots outside the
    // valid sequence clamp to the first/last valid bar.
    rawForDisplaySlot(slot) {
        this._ensureDisplayMap();
        const vc = this._validRaws.length;
        if (vc === 0) return 0;
        const s = Math.max(0, Math.min(vc - 1, Math.round(slot)));
        return this._validRaws[s];
    }

    // Display slot (float) at an X pixel coordinate.
    slotAtX(x) {
        this._ensureDisplayMap();
        const centerX = this.plotWidth / 2.0;
        return this.viewport.centerBarIndex + (x - centerX) / this.viewport.pixelsPerBar;
    }

    // Recenter the viewport so a raw bar index sits at the display center.
    // Converts the raw index into display-slot space for the viewport.
    setCenterBar(rawIndex) {
        this._ensureDisplayMap();
        if (!this.bars || this.bars.length === 0) {
            this.viewport.centerBarIndex = 0;
            return;
        }
        const i = Math.max(0, Math.min(this.bars.length - 1, Math.round(rawIndex)));
        this.viewport.centerBarIndex = this._displayOfRaw[i];
    }

    // Coordinate Transformation Engine (display-slot space)
    barToX(barIndex) {
        this._ensureDisplayMap();
        const centerX = this.plotWidth / 2.0;
        return centerX + (this.displayIndexOf(barIndex) - this.viewport.centerBarIndex) * this.viewport.pixelsPerBar;
    }

    // Direct slot to X coordinate (unclamped, works for past, visible, and future slots)
    slotToX(slot) {
        const centerX = this.plotWidth / 2.0;
        return centerX + (slot - this.viewport.centerBarIndex) * this.viewport.pixelsPerBar;
    }

    // Direct slot to Timestamp (continuous forward projection for future space)
    slotToTime(slot) {
        if (!this.bars || this.bars.length === 0) return Date.now();
        this._ensureDisplayMap();
        const vc = this._validRaws.length;
        if (vc === 0) return Date.now();
        const interval = this.getTimeframeMs();

        if (slot < 0) {
            const firstRaw = this._validRaws[0];
            const firstTime = this.barToTime(firstRaw);
            return firstTime + slot * interval;
        }
        if (slot >= vc) {
            const lastRaw = this._validRaws[vc - 1];
            const lastTime = this.barToTime(lastRaw);
            return lastTime + (slot - (vc - 1)) * interval;
        }
        const s = Math.round(slot);
        return this.barToTime(this._validRaws[s]);
    }

    // Inverse: nearest valid raw bar under an X pixel.
    xToBar(x) {
        this._ensureDisplayMap();
        return this.rawForDisplaySlot(this.slotAtX(x));
    }

    getEffectiveMainPlotHeight() {
        if (this.chartType === 'footprint' && this.showBarStats && this.viewport.pixelsPerBar >= 44) {
            return Math.max(100, this.mainPlotHeight - 75);
        }
        return this.mainPlotHeight;
    }

    priceToY(price) {
        const centerY = this.getEffectiveMainPlotHeight() / 2.0;
        if (this.viewport.logarithmicScale) {
            const logPrice = Math.log(price);
            const logCenter = Math.log(this.viewport.centerPrice);
            return centerY - (logPrice - logCenter) * this.viewport.pixelsPerPrice * this.viewport.centerPrice;
        }
        return centerY - (price - this.viewport.centerPrice) * this.viewport.pixelsPerPrice;
    }

    yToPrice(y) {
        const centerY = this.getEffectiveMainPlotHeight() / 2.0;
        if (this.viewport.logarithmicScale) {
            const logCenter = Math.log(this.viewport.centerPrice);
            const logPrice = logCenter - (y - centerY) / (this.viewport.pixelsPerPrice * this.viewport.centerPrice);
            return Math.exp(logPrice);
        }
        return this.viewport.centerPrice - (y - centerY) / this.viewport.pixelsPerPrice;
    }

    formatPrice(price) {
        if (price == null || !isFinite(price)) return '0.00';
        const num = Number(price);
        if (Math.abs(num) >= 1000) {
            return num.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
        } else if (Math.abs(num) >= 1) {
            return num.toFixed(2);
        } else {
            return num.toFixed(5);
        }
    }

    screenToChart(x, y) {
        return {
            barIndex: this.xToBar(x),
            price: this.yToPrice(y)
        };
    }

    chartToScreen(barIndex, price) {
        return {
            x: this.barToX(barIndex),
            y: this.priceToY(price)
        };
    }

    timeToBar(time) {
        if (!this.bars || this.bars.length === 0) return 0;
        let low = 0;
        let high = this.bars.length - 1;
        while (low <= high) {
            const mid = Math.floor((low + high) / 2);
            const midTime = this.barToTime(mid);
            if (midTime === time) return mid;
            if (midTime < time) low = mid + 1;
            else high = mid - 1;
        }
        return Math.max(0, Math.min(this.bars.length - 1, low));
    }

    timeToX(timeMs) {
        if (!this.bars || this.bars.length === 0) return -9999;
        const tfMs = this.getTimeframeMs(this.timeframe) || 60000;

        // Get actual time range of bar array
        const firstBarTime = this.barToTime(0);
        const lastBarTime  = this.barToTime(this.bars.length - 1);

        // ── Before first bar: project backwards from bar 0 ──
        if (timeMs < firstBarTime) {
            const barsBack = (timeMs - firstBarTime) / tfMs; // negative fractional bars
            return this.barToX(0) + barsBack * this.viewport.pixelsPerBar;
        }

        // ── After last bar's candle closes: project forward continuously ──
        if (timeMs > lastBarTime + tfMs) {
            const barsAhead = (timeMs - lastBarTime) / tfMs; // fractional bars ahead
            return this.barToX(this.bars.length - 1) + barsAhead * this.viewport.pixelsPerBar;
        }

        // ── Inside bar range: find the owning bar via binary search ──
        const barIdx  = this.timeToBar(timeMs);
        const barTime = this.barToTime(barIdx);
        const barX    = this.barToX(barIdx);
        const dt      = timeMs - barTime;
        const frac    = Math.max(0, Math.min(1.0, dt / tfMs));
        // Return the left-edge of the bar's pixel column + fractional offset
        return (barX - (this.viewport.pixelsPerBar / 2)) + (frac * this.viewport.pixelsPerBar);
    }


    barToTime(index) {
        if (!this.bars || this.bars.length === 0) return Date.now();
        const parseTs = (ts) => {
            if (!ts) return Date.now();
            if (typeof ts === 'number') return ts;
            let s = String(ts).trim();
            if (/^\d+$/.test(s)) {
                const n = parseInt(s, 10);
                return n < 1e11 ? n * 1000 : n;
            }
            if (/^\d{1,2}:\d{2}(:\d{2})?$/.test(s)) {
                const today = new Date().toISOString().slice(0, 10);
                s = `${today}T${s}`;
            }
            s = s.replace(' ', 'T');
            if (!s.endsWith('Z') && !s.includes('+') && !s.includes('-', 10)) {
                s += 'Z';
            }
            const parsed = Date.parse(s);
            return isNaN(parsed) ? Date.now() : parsed;
        };

        if (index < 0) {
            const firstTime = parseTs(this.bars[0].timestamp);
            const interval = this.getTimeframeMs();
            return firstTime + index * interval;
        }
        if (index >= this.bars.length) {
            const lastTime = parseTs(this.bars[this.bars.length - 1].timestamp);
            const interval = this.getTimeframeMs();
            return lastTime + (index - (this.bars.length - 1)) * interval;
        }
        const roundedIdx = Math.max(0, Math.min(this.bars.length - 1, Math.round(index)));
        return parseTs(this.bars[roundedIdx].timestamp);
    }

    // Returns a bar interval that keeps ~70px between time-axis labels.
    axisIndexInterval() {
        const ppb = Math.max(1, this.viewport.pixelsPerBar);
        const raw = Math.round(70 / ppb);
        const niceSteps = [1, 2, 3, 5, 10, 15, 20, 30, 60, 120, 240, 480, 720, 1440];
        for (const s of niceSteps) {
            if (raw <= s) return s;
        }
        return niceSteps[niceSteps.length - 1];
    }

    // Professional price precision by magnitude (MT5 style):
    // FX ~1.15xxx -> 5 digits, JPY ~150.xxx -> 3, gold ~2300.xx -> 2.
    priceDigits() {
        if (!this.bars || this.bars.length === 0) return 5;
        const last = Number(this.bars[this.bars.length - 1].close);
        if (!isFinite(last) || last <= 0) return 5;
        const abs = Math.abs(last);
        if (abs >= 1000) return 2;
        if (abs >= 100) return 3;
        if (abs >= 20) return 4;
        return 5;
    }

    // Kept for backward compatibility with order forms.
    getDigitsForSymbol() {
        return this.priceDigits();
    }

    nicePriceStep(minPrice, maxPrice) {
        const priceRange = (maxPrice - minPrice) || 0.001;
        const targetLinesCount = 8;
        const rawStep = priceRange / targetLinesCount;
        const orderOfMagnitude = Math.pow(10, Math.floor(Math.log10(rawStep || 0.001)));
        const normalizedStep = (rawStep / orderOfMagnitude) || 1.0;
        let multiplier = 1;
        if (normalizedStep < 1.5) multiplier = 1;
        else if (normalizedStep < 3.5) multiplier = 2;
        else if (normalizedStep < 7.5) multiplier = 5;
        else multiplier = 10;
        return multiplier * orderOfMagnitude;
    }

    formatTimeLabel(ts, spanMs) {
        const d = new Date(ts);
        if (isNaN(d.getTime())) return '';
        const hh = String(d.getHours()).padStart(2, '0');
        const mm = String(d.getMinutes()).padStart(2, '0');
        const day = d.getDate();
        const mon = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'][d.getMonth()];
        const year = String(d.getFullYear()).slice(2);
        const dayMs = 86400000;

        if (spanMs < 1.5 * dayMs) {
            // Seconds resolution for sub-minute spans
            if (spanMs < 180000) {
                const ss = String(d.getSeconds()).padStart(2, '0');
                return `${hh}:${mm}:${ss}`;
            }
            // Intraday: HH:MM, promote to date at midnight boundaries.
            if (hh === '00' && mm === '00') return `${day} ${mon}`;
            return `${hh}:${mm}`;
        }
        if (spanMs < 45 * dayMs) {
            // Multi-day: "DD MMM".
            return `${day} ${mon}`;
        }
        // Long spans: "MMM 'YY", with year shown at month starts.
        if (d.getDate() <= 7) return `${mon} '${year}`;
        return mon;
    }

    // Exact candle timestamp for the floating crosshair label, respecting the
    // active timeframe. intraday => "24 Jul 14:35"; daily/weekly/monthly use
    // date-only granularity so it matches the bar's period open.
    crosshairTimeLabel(barIdx) {
        if (!this.bars || this.bars.length === 0) return '';
        const idx = Math.max(0, Math.min(this.bars.length - 1, Math.round(barIdx)));
        const bar = this.bars[idx];
        if (!bar || !bar.timestamp) return '';
        const d = new Date(bar.timestamp);
        if (isNaN(d.getTime())) {
            // Fall back to the raw stored string when Date parsing fails.
            return String(bar.timestamp).slice(0, 19);
        }
        const tfs = (this.timeframe || '').toLowerCase();
        const day = d.getDate();
        const mon = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'][d.getMonth()];
        const year = d.getFullYear();
        const hh = String(d.getHours()).padStart(2, '0');
        const mm = String(d.getMinutes()).padStart(2, '0');

        // Compact intraday: "24 Jul 14:35" (matches TradingView's crosshair
        // legend). For 1m/5m/15m/1H/4H show time; for D/W/M date only.
        if (tfs === '1m' || tfs === 'm1' || tfs === '5m' || tfs === '15m' ||
            tfs === '1h' || tfs === 'h1' || tfs === '4h' || tfs === 'h4' ||
            tfs === '1min' || tfs === '5min' || tfs === '15min') {
            return `${day} ${mon} ${hh}:${mm}`;
        }
        return `${day} ${mon} ${year}`;
    }

    updateVisibleRanges() {
        this.viewport.maxVisiblePrice = this.yToPrice(0);
        this.viewport.minVisiblePrice = this.yToPrice(this.mainPlotHeight);
        this.viewport.visibleStartTime = this.barToTime(this.xToBar(0));
        this.viewport.visibleEndTime = this.barToTime(this.xToBar(this.plotWidth));
    }

    fitToScreen(force = false) {
        if (!this.bars || this.bars.length === 0) return;
        if (!force && this.viewport.manualScale) return;

        let minPrice = Infinity;
        let maxPrice = -Infinity;

        // In replay, never autoscale to future bars: only scale to the
        // revealed range so the price axis does not leak future data.
        const endIdx = (this.replayIndex !== null && this.replayIndex !== undefined)
            ? Math.min(this.replayIndex, this.bars.length - 1)
            : this.bars.length - 1;

        for (let i = 0; i <= endIdx; i++) {
            const bar = this.bars[i];
            if (!bar) continue;
            const h = Number(bar.high);
            const l = Number(bar.low);
            if (!isNaN(h)) maxPrice = Math.max(maxPrice, h);
            if (!isNaN(l)) minPrice = Math.min(minPrice, l);
        }

        const lastClose = (this.bars && this.bars.length > 0) ? Number(this.bars[this.bars.length - 1].close) : 1.1595;
        const base = (!isNaN(lastClose) && lastClose > 0) ? lastClose : 1.1595;
        const spreadEps = (base > 10.0) ? base * 0.005 : 0.0020;

        if (!isFinite(minPrice) || !isFinite(maxPrice)) {
            minPrice = base - spreadEps;
            maxPrice = base + spreadEps;
        } else if (minPrice >= maxPrice) {
            minPrice = minPrice - spreadEps;
            maxPrice = maxPrice + spreadEps;
        }

        const priceRange = (maxPrice - minPrice) || spreadEps;
        const padding = priceRange * 0.15;
        const adjustedMin = minPrice - padding;
        const adjustedMax = maxPrice + padding;

        const plotW = Math.max(100, this.plotWidth);
        const plotH = Math.max(100, this.mainPlotHeight);

        const targetBars = this.chartType === 'footprint' ? 18.0 : 45.0;
        const minPpb = this.chartType === 'footprint' ? 45.0 : 4.0;
        const maxPpb = this.chartType === 'footprint' ? 70.0 : 100.0;
        this.viewport.pixelsPerBar = Math.max(minPpb, Math.min(maxPpb, plotW / targetBars));
        this.viewport.centerBarIndex = Math.max(0, this.validBarCount - 1) - (plotW / 2.0) / this.viewport.pixelsPerBar + this.viewport.futureMargin;
        this.viewport.centerPrice = (adjustedMin + adjustedMax) / 2.0;
        this.viewport.pixelsPerPrice = plotH / (adjustedMax - adjustedMin);
        this.viewport.autoScale = true;
        this.viewport.manualScale = false;

        this.indicators.calculateAll(this.bars);
    }

    /**
     * Replay Mode: Auto-anchors the viewport horizontally and vertically to follow
     * the active replay candle, order levels (Entry, TP, SL), and recent price action.
     * Prevents candles from drifting out of view during visual backtesting.
     */
    anchorToCurrentPrice(force = false) {
        if (!this.bars || this.bars.length === 0) return;
        const curBarIdx = (this.replayActive && this.replayIndex !== null)
            ? Math.min(this.replayIndex, this.bars.length - 1)
            : this.bars.length - 1;
        if (curBarIdx < 0) return;

        if (force) {
            this.viewport.manualScale = false;
            this.viewport.autoScale = true;
            this.autoAnchorPrice = true;
        }

        // Horizontal positioning: MetaTrader 5 / TradingView style right-shift.
        // Positions the current candle at ~72% of the plot width, leaving ~28%
        // breathing room on the right for forward projection, TP/SL, and order pills.
        const displayIdx = this.displayIndexOf(curBarIdx);
        const shiftPixels = this.plotWidth * 0.22;
        this.viewport.centerBarIndex = displayIdx - shiftPixels / this.viewport.pixelsPerBar;

        // Vertical price scaling:
        // Lookback over visible bars up to curBarIdx (~60-80 bars depending on zoom)
        const visibleLookback = Math.max(20, Math.min(100, Math.round(this.plotWidth / this.viewport.pixelsPerBar)));
        const startLookback = Math.max(0, curBarIdx - visibleLookback);

        let minP = Infinity;
        let maxP = -Infinity;

        for (let i = startLookback; i <= curBarIdx; i++) {
            const b = this.bars[i];
            if (!b) continue;
            const h = Number(b.high);
            const l = Number(b.low);
            if (!isNaN(h) && isFinite(h)) maxP = Math.max(maxP, h);
            if (!isNaN(l) && isFinite(l)) minP = Math.min(minP, l);
        }

        // Include any active replay order lines that are within or near visibility
        if (this.replayOrders && this.replayOrders.size > 0) {
            for (const [ticket, order] of this.replayOrders.entries()) {
                if (!order.closed || (order.exitBarIdx !== undefined && curBarIdx >= order.entryBarIdx && curBarIdx <= order.exitBarIdx)) {
                    if (order.entryPrice && isFinite(order.entryPrice)) {
                        minP = Math.min(minP, order.entryPrice);
                        maxP = Math.max(maxP, order.entryPrice);
                    }
                    if (order.tpPrice && isFinite(order.tpPrice)) {
                        minP = Math.min(minP, order.tpPrice);
                        maxP = Math.max(maxP, order.tpPrice);
                    }
                    if (order.slPrice && isFinite(order.slPrice)) {
                        minP = Math.min(minP, order.slPrice);
                        maxP = Math.max(maxP, order.slPrice);
                    }
                }
            }
        }

        if (isFinite(minP) && isFinite(maxP) && minP > 0) {
            if (minP >= maxP) {
                const spread = minP * 0.002 || 0.002;
                minP -= spread;
                maxP += spread;
            }
            const range = maxP - minP;
            // 16% breathing room (8% top, 8% bottom)
            const padding = range * 0.16;
            const adjustedMin = minP - padding;
            const adjustedMax = maxP + padding;
            const plotH = Math.max(100, this.mainPlotHeight);
            this.viewport.centerPrice = (adjustedMin + adjustedMax) / 2.0;
            this.viewport.pixelsPerPrice = plotH / (adjustedMax - adjustedMin);
        }
    }

    setInstrument(symbol) {
        if (this.replayActive || (window.isBacktestMode && window.isBacktestMode())) {
            console.log(`setInstrument(${symbol}) ignored — backtest active.`);
            return;
        }
        this.symbol = symbol;
        this.bars = [];
        this._forceFitNext = true;
        if (typeof localStorage !== 'undefined') {
            try { localStorage.setItem('trustledger_active_symbol', symbol); } catch (e) {}
        }

        // Sync header search and dropdown controls
        const dropdown = document.getElementById('symbol-dropdown');
        const input = document.getElementById('symbol-input');
        if (dropdown && dropdown.value !== symbol) dropdown.value = symbol;
        if (input && input.value !== symbol) input.value = symbol;
        const title = document.getElementById('chart-title-asset');
        if (title) title.textContent = symbol;

        // Sync active workspace tab in workspace manager
        if (window.workspaceManagerInstance && typeof window.workspaceManagerInstance.updateActiveWorkspaceSymbol === 'function') {
            window.workspaceManagerInstance.updateActiveWorkspaceSymbol(symbol);
        } else if (window.workspaceUIBridgeInstance && typeof window.workspaceUIBridgeInstance.renderTabs === 'function') {
            window.workspaceUIBridgeInstance.renderTabs();
        }

        this.fetchHistoricalData();
        if (this.showGEX) {
            this.fetchGEXData();
        }
        this._sendSubscribe();
        if (window._liveWs && window._liveWs.readyState === WebSocket.OPEN) {
            try {
                window._liveWs.send(JSON.stringify({ event: 'subscribe', symbol: this.symbol, timeframe: this.timeframe || '1m' }));
            } catch (e) {}
        }
        if (window._orderFlowWs && window._orderFlowWs.readyState === WebSocket.OPEN) {
            try {
                window._orderFlowWs.send(JSON.stringify({ event: 'subscribe', symbol: this.symbol, timeframe: this.timeframe || '1m' }));
            } catch (e) {}
        }
        if (window._regimePollNow) window._regimePollNow();
    }

    setTimeframe(tf) {
        if (this.replayActive || (window.isBacktestMode && window.isBacktestMode())) {
            console.log(`setTimeframe(${tf}) ignored — backtest active.`);
            return;
        }
        this.timeframe = tf;
        this.bars = [];
        this._forceFitNext = true;
        if (typeof localStorage !== 'undefined') {
            try { localStorage.setItem('trustledger_active_timeframe', tf); } catch (e) {}
        }
        this.fetchHistoricalData();
        // Immediately re-evaluate the regime for the new timeframe so the
        // top-right meter reflects the current chart without waiting for the
        // next 15s poll cycle.
        if (window._regimePollNow) window._regimePollNow();
    }

    addL2Depth(bids, asks) {
        if (!this.bars || this.bars.length === 0) return;
        const now = Date.now();
        const cleanBids = (bids || []).slice(0, 25).map(b => [Number(b[0]), Number(b[1]) || 0]).filter(b => !isNaN(b[0]));
        const cleanAsks = (asks || []).slice(0, 25).map(a => [Number(a[0]), Number(a[1]) || 0]).filter(a => !isNaN(a[0]));

        this.latestL2Depth = { bids: cleanBids, asks: cleanAsks, timestamp: now };

        // Append to 4000-snapshot circular ring buffer (covers ~2 hours at ~2s per snap)
        if (!this.depthRingBuffer) this.depthRingBuffer = [];
        this.depthRingBuffer.push({
            timestamp: now,
            bids: cleanBids,
            asks: cleanAsks
        });
        if (this.depthRingBuffer.length > 4000) {
            this.depthRingBuffer.shift();
        }

        // If footprint chart is active, inject L2 depth into the last bar's footprint
        if (this.chartType === 'footprint') {
            const lastBar = this.bars[this.bars.length - 1];
            if (lastBar) {
                this._ensureBarFootprint(lastBar);
                const rungStep = this._getFootprintRungStep(Number(lastBar.low), Number(lastBar.high));
                if (cleanBids && cleanBids.length) {
                    cleanBids.slice(0, 10).forEach(b => {
                        const p = b[0];
                        const s = b[1];
                        const bucket = this._toFootprintBucket(p, rungStep);
                        if (!lastBar.footprint[bucket]) lastBar.footprint[bucket] = { bid: 0, ask: 0 };
                        lastBar.footprint[bucket].bid = Math.max(lastBar.footprint[bucket].bid, s);
                    });
                }
                if (cleanAsks && cleanAsks.length) {
                    cleanAsks.slice(0, 10).forEach(a => {
                        const p = a[0];
                        const s = a[1];
                        const bucket = this._toFootprintBucket(p, rungStep);
                        if (!lastBar.footprint[bucket]) lastBar.footprint[bucket] = { bid: 0, ask: 0 };
                        lastBar.footprint[bucket].ask = Math.max(lastBar.footprint[bucket].ask, s);
                    });
                }
                lastBar._microstructureDirty = true;
                this.requestRedraw();
            }
        } else if (this.showLiquidityHeatmap) {
            this.requestRedraw();
        }
    }

    _getFootprintRungStep(low, high) {
        const curBar = (this.bars && this.bars.length > 0) ? this.bars[this.bars.length - 1] : null;
        const price = (curBar && curBar.close) ? Number(curBar.close) : ((low && high) ? (Number(low) + Number(high)) / 2 : 80000);
        const sym = (this.symbol || '').toUpperCase();

        if (sym.includes('BTC') || price >= 20000) {
            return 5.0; // Institutional $5.00 ticks for BTCUSDT (Sierra Chart global standard)
        } else if (sym.includes('ETH') || (price >= 1500 && price < 20000)) {
            return 1.0; // $1.00 ticks for ETH & Gold (XAUUSD)
        } else if (price >= 10 && price < 1500) {
            return 0.10; // $0.10 ticks for SOL, equities
        } else if (sym.includes('JPY')) {
            return 0.02; // 2 pips
        } else {
            return 0.0001; // 1 pip standard FX (EURUSD, GBPUSD)
        }
    }

    _toFootprintBucket(price, step) {
        const s = step || this._getFootprintRungStep(price * 0.99, price * 1.01);
        const rounded = Math.round(price / s) * s;
        return rounded.toFixed(price >= 1000 ? (s >= 1 ? 0 : 2) : (price >= 1 ? 4 : 5));
    }

    _ensureBarFootprint(bar) {
        if (!bar) return null;
        const low = Number(bar.low), high = Number(bar.high);
        const open = Number(bar.open), close = Number(bar.close);
        const rungStep = this._getFootprintRungStep(low, high);

        // If bar.footprint already exists, preserve it! Never zero-fill untraded wick levels!
        if (bar.footprint && typeof bar.footprint === 'object') {
            const keys = Object.keys(bar.footprint);
            if (keys.length > 0) {
                return bar.footprint;
            }
        }

        const rawVol = Number(bar.volume) || (bar.tick_volume ? Number(bar.tick_volume) : 50);
        // Normalize volume scale so each candle has roughly 1,200 to 5,000 total volume like DeepCharts
        const totalVol = rawVol < 200 ? rawVol * 30 : (rawVol < 800 ? rawVol * 6 : rawVol);

        const fp = {};
        const isBull = close >= open;
        const rungs = [];

        // Build discrete quantized rungs only between low and high
        const qLow = Math.floor(low / rungStep) * rungStep;
        const qHigh = Math.ceil(high / rungStep) * rungStep;

        for (let p = qHigh; p >= qLow - rungStep * 0.1; p -= rungStep) {
            const bucketStr = this._toFootprintBucket(p, rungStep);
            rungs.push({ price: p, key: bucketStr });
        }
        if (rungs.length === 0) {
            const key = this._toFootprintBucket(close, rungStep);
            rungs.push({ price: close, key });
        }

        // Intra-bar auction volume profile across the full candle (top to bottom):
        // Sierra Chart / Exocharts distribution: Peak at POC (value area), smoothly tapering
        // to high and low wicks, so EVERY level reached by the candle has auction volume.
        const pocPrice = isBull ? (open * 0.35 + close * 0.65) : (open * 0.65 + close * 0.35);
        const candleRange = Math.max(rungStep * 2, high - low);

        let sumWeights = 0;
        const weights = rungs.map(r => {
            const dist = Math.abs(r.price - pocPrice);
            const u = dist / (candleRange * 0.45 + 0.0001);
            // Bell curve with baseline at the extreme wicks so full candle is filled top to bottom
            const w = 0.15 + 0.85 * Math.exp(-2.2 * u * u);
            sumWeights += w;
            return w;
        });

        rungs.forEach((r, idx) => {
            const w = weights[idx];
            if (w <= 0 || sumWeights <= 0) return;
            const calcVol = Math.max(2, Math.round(totalVol * (w / sumWeights)));
            const rungVol = calcVol;
            let buyRatio = isBull ? 0.54 : 0.46;
            if (r.price > pocPrice) buyRatio += 0.10;
            else buyRatio -= 0.10;

            // Micro-variance for natural market order flow
            const pseudoRand = (Math.sin(r.price * 10000 + idx) + 1) / 2;
            buyRatio += (pseudoRand - 0.5) * 0.22;
            buyRatio = Math.max(0.12, Math.min(0.88, buyRatio));

            const askVol = Math.max(1, Math.round(rungVol * buyRatio));
            const bidVol = Math.max(1, Math.round(rungVol * (1 - buyRatio)));
            fp[r.key] = { bid: bidVol, ask: askVol };
        });

        bar.footprint = fp;
        bar._microstructureDirty = true;
        return fp;
    }

    _calculateFootprintMicrostructure(bar) {
        if (!bar) return null;
        if (bar._microstructure && !bar._microstructureDirty) {
            return bar._microstructure;
        }

        const fp = this._ensureBarFootprint(bar);
        const keys = Object.keys(fp || {});
        if (keys.length === 0) {
            bar._microstructure = {
                rungs: [],
                pocKey: null,
                maxRungVol: 1,
                maxDeltaMagnitude: 1,
                barTotalBid: 0,
                barTotalAsk: 0,
                barTotalVolume: 0,
                barDelta: 0,
                deltaPercent: 0,
                vahPrice: Number(bar.high || 0),
                valPrice: Number(bar.low || 0),
                stackedBuyZones: [],
                stackedSellZones: [],
                unfinishedHigh: false,
                unfinishedLow: false
            };
            bar._microstructureDirty = false;
            return bar._microstructure;
        }

        // Sort ascending by price for diagonal auction comparison
        const parsedKeys = keys.map(k => ({ key: k, price: parseFloat(k) })).filter(item => !isNaN(item.price));
        parsedKeys.sort((a, b) => a.price - b.price);

        const rungs = [];
        let barTotalBid = 0;
        let barTotalAsk = 0;
        let pocKey = null;
        let maxRungVol = 1;
        let maxDeltaMagnitude = 1;

        parsedKeys.forEach(p => {
            const item = fp[p.key] || { bid: 0, ask: 0 };
            const bid = Math.round(Number(item.bid) || 0);
            const ask = Math.round(Number(item.ask) || 0);
            const total = bid + ask;
            if (total <= 0) return; // Sparse footprint: skip untraded price levels
            const delta = ask - bid;
            barTotalBid += bid;
            barTotalAsk += ask;

            if (total > maxRungVol) {
                maxRungVol = total;
                pocKey = p.key;
            }
            if (Math.abs(delta) > maxDeltaMagnitude) {
                maxDeltaMagnitude = Math.abs(delta);
            }

            rungs.push({
                price: p.price,
                key: p.key,
                bid,
                ask,
                total,
                delta,
                isBuyImbalance: false,
                isSellImbalance: false
            });
        });

        // 1. Diagonal Auction Imbalances
        // Institutional crossing compares Ask[k] vs Bid[k-1] (buyers lifting offer)
        // and Bid[k-1] vs Ask[k] (sellers hitting bid)
        const ratio = this.imbalanceRatio || 3.0;
        const minVol = this.minImbalanceVolume || 10;

        for (let k = 0; k < rungs.length; k++) {
            const ask = rungs[k].ask;
            const bidBelow = (k > 0) ? rungs[k - 1].bid : 0;
            if (ask >= minVol) {
                if (bidBelow === 0 || ask >= bidBelow * ratio) {
                    rungs[k].isBuyImbalance = true;
                }
            }

            if (k > 0) {
                const bid = rungs[k - 1].bid;
                const askAbove = rungs[k].ask;
                if (bid >= minVol) {
                    if (askAbove === 0 || bid >= askAbove * ratio) {
                        rungs[k - 1].isSellImbalance = true;
                    }
                }
            }
        }

        // 2. Stacked Imbalances (>= threshold consecutive rungs)
        const threshold = this.stackedImbalanceThreshold || 3;
        const stackedBuyZones = [];
        const stackedSellZones = [];

        let bRun = 0, bStart = -1;
        let sRun = 0, sStart = -1;

        for (let k = 0; k < rungs.length; k++) {
            if (rungs[k].isBuyImbalance) {
                if (bRun === 0) bStart = k;
                bRun++;
            } else {
                if (bRun >= threshold && bStart >= 0) {
                    stackedBuyZones.push({
                        priceLow: rungs[bStart].price,
                        priceHigh: rungs[k - 1].price
                    });
                }
                bRun = 0;
                bStart = -1;
            }

            if (rungs[k].isSellImbalance) {
                if (sRun === 0) sStart = k;
                sRun++;
            } else {
                if (sRun >= threshold && sStart >= 0) {
                    stackedSellZones.push({
                        priceLow: rungs[sStart].price,
                        priceHigh: rungs[k - 1].price
                    });
                }
                sRun = 0;
                sStart = -1;
            }
        }
        if (bRun >= threshold && bStart >= 0) {
            stackedBuyZones.push({
                priceLow: rungs[bStart].price,
                priceHigh: rungs[rungs.length - 1].price
            });
        }
        if (sRun >= threshold && sStart >= 0) {
            stackedSellZones.push({
                priceLow: rungs[sStart].price,
                priceHigh: rungs[rungs.length - 1].price
            });
        }

        // 3. Unfinished Auction Detection
        // 3. Unfinished Auction Detection (Strict volume threshold)
        let unfinishedHigh = false;
        let unfinishedLow = false;
        if (rungs.length >= 2) {
            const topRung = rungs[rungs.length - 1];
            const botRung = rungs[0];
            if (topRung.ask > 0 && topRung.bid > 0) unfinishedHigh = true;
            if (botRung.bid > 0 && botRung.ask > 0) unfinishedLow = true;
            const minVol = (this.minImbalanceVolume || 10) * 1.5;
            if (topRung.ask >= minVol && topRung.bid >= minVol) unfinishedHigh = true;
            if (botRung.bid >= minVol && botRung.ask >= minVol) unfinishedLow = true;
        }

        // 4. 70% Value Area
        const totalBarVol = barTotalBid + barTotalAsk;
        let vahPrice = Number(bar.high || 0);
        let valPrice = Number(bar.low || 0);

        if (rungs.length > 0 && totalBarVol > 0) {
            let pIdx = rungs.findIndex(r => r.key === pocKey);
            if (pIdx === -1) pIdx = Math.floor(rungs.length / 2);

            const targetVA = totalBarVol * 0.70;
            let vaSum = rungs[pIdx] ? rungs[pIdx].total : 0;
            let up = pIdx + 1;
            let down = pIdx - 1;

            while (vaSum < targetVA && (up < rungs.length || down >= 0)) {
                const upVol = (up < rungs.length) ? rungs[up].total : 0;
                const downVol = (down >= 0) ? rungs[down].total : 0;
                if (upVol >= downVol && up < rungs.length) {
                    vaSum += upVol;
                    up++;
                } else if (down >= 0) {
                    vaSum += downVol;
                    down--;
                } else {
                    break;
                }
            }
            const topIdx = Math.min(rungs.length - 1, Math.max(0, up - 1));
            const botIdx = Math.max(0, Math.min(rungs.length - 1, down + 1));
            vahPrice = rungs[topIdx].price;
            valPrice = rungs[botIdx].price;
        }

        const barDelta = barTotalAsk - barTotalBid;
        bar._microstructure = {
            rungs,
            pocKey,
            maxRungVol,
            maxDeltaMagnitude,
            barTotalBid,
            barTotalAsk,
            barTotalVolume: totalBarVol,
            barDelta,
            deltaPercent: totalBarVol > 0 ? (barDelta / totalBarVol) * 100 : 0,
            vahPrice,
            valPrice,
            stackedBuyZones,
            stackedSellZones,
            unfinishedHigh,
            unfinishedLow
        };
        bar._microstructureDirty = false;
        return bar._microstructure;
    }

    _computeCumulativeDelta() {
        if (!this.bars || this.bars.length === 0) return;
        let running = 0;
        for (let i = 0; i < this.bars.length; i++) {
            const b = this.bars[i];
            const ms = this._calculateFootprintMicrostructure(b);
            running += (ms ? ms.barDelta : 0);
            b.cumDelta = running;
            if (b.minDelta === undefined) b.minDelta = Math.min(0, ms ? ms.barDelta : 0);
            if (b.maxDelta === undefined) b.maxDelta = Math.max(0, ms ? ms.barDelta : 0);
        }
    }

    addTick(price, bidVol, askVol, size, side, authBar, tickTimestamp) {
        if (this.replayActive) return;
        // Live ticks must never mutate the chart while a backtest is active,
        // even during select mode (replayActive is false there).
        if (window.isBacktestMode && window.isBacktestMode()) return;

        price = Number(price);
        if (isNaN(price) || price <= 0) return;

        // Outlier & cross-symbol isolation protection:
        // Reject ticks with extreme deviation (>25%) from current candle close to prevent cross-symbol pollution
        if (this.bars && this.bars.length > 0) {
            const curClose = Number(this.bars[this.bars.length - 1].close);
            if (curClose > 0 && Math.abs(price - curClose) / curClose > 0.25) {
                console.warn(`[Chart] Dropped outlier tick: ${price} for ${this.symbol} (current close: ${curClose})`);
                return;
            }
        }

        // 1. Resolve tick timestamp
        let tickMs = 0;
        if (tickTimestamp) {
            tickMs = typeof tickTimestamp === 'number' ? tickTimestamp : Date.parse(tickTimestamp);
        } else if (authBar && (authBar.time || authBar.timestamp)) {
            const tVal = authBar.time || authBar.timestamp;
            tickMs = typeof tVal === 'number' ? (tVal < 1e11 ? tVal * 1000 : tVal) : Date.parse(tVal);
        }
        if (!tickMs || isNaN(tickMs)) tickMs = Date.now();

        const tf = (this.timeframe || '1m').toString().toLowerCase().trim();
        const isTick = tf.endsWith('t') || tf.includes('tick');
        const isRange = tf.endsWith('r') || tf.includes('range');
        const tfMs = this.getTimeframeMs(this.timeframe);

        const pad = (n) => String(n).padStart(2, '0');
        const tradeSize = Number(size) || 1;

        // If bars array is empty, bootstrap the first forming bar
        if (!this.bars || this.bars.length === 0) {
            const bucketMs = tfMs > 0 ? Math.floor(tickMs / tfMs) * tfMs : tickMs;
            const d = new Date(bucketMs);
            const tsStr = `${d.getUTCFullYear()}-${pad(d.getUTCMonth()+1)}-${pad(d.getUTCDate())} ${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}:00`;
            const firstBar = {
                timestamp: tsStr,
                open: price,
                high: price,
                low: price,
                close: price,
                volume: tradeSize,
                _tickCount: 1,
                footprint: {}
            };
            this._ensureBarFootprint(firstBar);
            this.bars = [firstBar];
            this.recalculateIndicators();
            this.requestRedraw();
            return;
        }

        let lastBar = this.bars[this.bars.length - 1];

        // 2. Deterministic Bar Rollover Check (Institutional Sierra Chart / REA Benchmark)
        let needNewBar = false;
        let newBarTimestamp = '';

        if (isTick) {
            const targetTicks = parseInt(tf, 10) || 10;
            if ((lastBar._tickCount || 0) >= targetTicks) {
                needNewBar = true;
                const d = new Date(tickMs);
                newBarTimestamp = `${d.getUTCFullYear()}-${pad(d.getUTCMonth()+1)}-${pad(d.getUTCDate())} ${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}:${pad(d.getUTCSeconds())}`;
            }
        } else if (isRange) {
            const targetRanges = parseInt(tf, 10) || 10;
            const pipSize = this.symbol && this.symbol.includes('JPY') ? 0.01 : (price > 500 ? 1.0 : 0.0001);
            const targetSpread = targetRanges * pipSize;
            if (lastBar.open !== undefined && Math.abs(price - lastBar.open) >= targetSpread) {
                needNewBar = true;
                const d = new Date(tickMs);
                newBarTimestamp = `${d.getUTCFullYear()}-${pad(d.getUTCMonth()+1)}-${pad(d.getUTCDate())} ${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}:${pad(d.getUTCSeconds())}`;
            }
        } else if (tfMs > 0) {
            const currentBucketMs = Math.floor(tickMs / tfMs) * tfMs;
            let lastBarMs = 0;
            if (lastBar && lastBar.timestamp) {
                let tsStr = String(lastBar.timestamp).trim();
                if (/^\d{1,2}:\d{2}(:\d{2})?$/.test(tsStr)) {
                    const today = new Date().toISOString().slice(0, 10);
                    tsStr = `${today}T${tsStr}`;
                }
                tsStr = tsStr.replace(' ', 'T');
                if (!tsStr.endsWith('Z') && !tsStr.includes('+')) tsStr += 'Z';
                const p = Date.parse(tsStr);
                if (!isNaN(p)) {
                    lastBarMs = Math.floor(p / tfMs) * tfMs;
                }
            }
            if (lastBarMs > 0 && currentBucketMs > lastBarMs) {
                needNewBar = true;
                const d = new Date(currentBucketMs);
                newBarTimestamp = `${d.getUTCFullYear()}-${pad(d.getUTCMonth()+1)}-${pad(d.getUTCDate())} ${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}:00`;
            }
        }

        if (needNewBar) {
            // Finalize & seal the previous bar
            if (lastBar) {
                this._calculateFootprintMicrostructure(lastBar);
                lastBar._microstructureDirty = false;
            }
            // Spawn brand new candle: Open is strictly and immutably set to first trade price
            const newBar = {
                timestamp: newBarTimestamp,
                open: price,
                high: price,
                low: price,
                close: price,
                volume: tradeSize,
                _tickCount: 1,
                footprint: {}
            };
            this._ensureBarFootprint(newBar);
            this.bars.push(newBar);
            if (this.bars.length > 2000) this.bars.shift();
            lastBar = newBar;
            this.recalculateIndicators();
        } else {
            // In the forming candle:
            // RULE: Open price is immutable once set on first trade! Never overwrite it!
            if (lastBar.open === undefined || lastBar.open === null || isNaN(lastBar.open)) {
                if (authBar && (authBar.bar_open !== undefined || authBar.open !== undefined)) {
                    const bOpen = Number(authBar.bar_open ?? authBar.open);
                    lastBar.open = (!isNaN(bOpen) && bOpen > 0) ? bOpen : price;
                } else {
                    lastBar.open = price;
                }
            }
            lastBar.high = Math.max(Number(lastBar.high) || price, price);
            lastBar.low = Math.min(Number(lastBar.low) || price, price);
            lastBar.close = price;
            lastBar.volume = (Number(lastBar.volume) || 0) + tradeSize;
            lastBar._tickCount = (lastBar._tickCount || 0) + 1;
        }

        // 3. Maintain live footprint rungs
        this._ensureBarFootprint(lastBar);
        const rungStep = this._getFootprintRungStep(Number(lastBar.low), Number(lastBar.high));
        const bucket = this._toFootprintBucket(price, rungStep);
        if (!lastBar.footprint[bucket]) {
            lastBar.footprint[bucket] = { bid: 0, ask: 0 };
        }
        const s = (side || '').toUpperCase();
        if (s === 'BUY' || s === 'ASK') {
            lastBar.footprint[bucket].ask += tradeSize;
        } else if (s === 'SELL' || s === 'BID') {
            lastBar.footprint[bucket].bid += tradeSize;
        } else {
            if (price >= (lastBar.open || price)) {
                lastBar.footprint[bucket].ask += tradeSize;
            } else {
                lastBar.footprint[bucket].bid += tradeSize;
            }
        }
        lastBar._microstructureDirty = true;

        this.indicators.updateAll(this.bars.length - 1, this.bars);

        if (this.viewport.autoScale) {
            this.runAutoScale();
        }

        if (window.workspaceUIBridgeInstance && typeof window.workspaceUIBridgeInstance.updateActiveTabMetrics === 'function') {
            window.workspaceUIBridgeInstance.updateActiveTabMetrics();
        }
        this.requestRedraw();
    }

    resampleBars(rawBars, targetTf) {
        if (!rawBars || rawBars.length === 0) return rawBars;
        const tf = (targetTf || this.timeframe || '1m').toString().toLowerCase().trim();
        if (tf === '1m') return rawBars;

        // Tick bars
        if (tf.endsWith('t') || tf.includes('tick')) {
            const tickCount = parseInt(tf, 10) || 10;
            const res = [];
            let currentBar = null;
            let counter = 0;
            for (let i = 0; i < rawBars.length; i++) {
                const b = rawBars[i];
                if (!currentBar) {
                    currentBar = { ...b, volume: b.volume || 1, _tickCount: 1 };
                    counter = 1;
                } else {
                    currentBar.high = Math.max(currentBar.high, b.high);
                    currentBar.low = Math.min(currentBar.low, b.low);
                    currentBar.close = b.close;
                    currentBar.volume += (b.volume || 1);
                    counter++;
                    currentBar._tickCount = counter;
                }
                if (counter >= tickCount) {
                    res.push(currentBar);
                    currentBar = null;
                    counter = 0;
                }
            }
            if (currentBar) res.push(currentBar);
            return res.length > 0 ? res : rawBars;
        }

        // Range bars
        if (tf.endsWith('r') || tf.includes('range')) {
            const rangeCount = parseInt(tf, 10) || 10;
            const pipSize = this.symbol.includes('JPY') ? 0.01 : (rawBars[0].close > 500 ? 1.0 : 0.0001);
            const rangeSpan = rangeCount * pipSize;
            const res = [];
            let currentBar = null;
            for (let i = 0; i < rawBars.length; i++) {
                const b = rawBars[i];
                if (!currentBar) {
                    currentBar = { ...b };
                } else {
                    currentBar.high = Math.max(currentBar.high, b.high);
                    currentBar.low = Math.min(currentBar.low, b.low);
                    currentBar.close = b.close;
                    currentBar.volume = (currentBar.volume || 0) + (b.volume || 0);
                    if (Math.abs(currentBar.close - currentBar.open) >= rangeSpan) {
                        res.push(currentBar);
                        currentBar = null;
                    }
                }
            }
            if (currentBar) res.push(currentBar);
            return res.length > 0 ? res : rawBars;
        }

        const tfMs = this.getTimeframeMs(tf);
        if (!tfMs || tfMs <= 60000) return rawBars;

        if (rawBars.length >= 2) {
            const t0 = new Date(String(rawBars[0].timestamp).replace(' ', 'T') + (String(rawBars[0].timestamp).endsWith('Z') ? '' : 'Z')).getTime();
            const t1 = new Date(String(rawBars[1].timestamp).replace(' ', 'T') + (String(rawBars[1].timestamp).endsWith('Z') ? '' : 'Z')).getTime();
            if (!isNaN(t0) && !isNaN(t1)) {
                const diff = Math.abs(t1 - t0);
                if (Math.abs(diff - tfMs) < tfMs * 0.25) {
                    return rawBars;
                }
            }
        }

        const res = [];
        let currentBucket = null;
        for (let i = 0; i < rawBars.length; i++) {
            const b = rawBars[i];
            let t = 0;
            if (b.timestamp) {
                let s = String(b.timestamp).trim().replace(' ', 'T');
                if (!s.endsWith('Z') && !s.includes('+')) s += 'Z';
                t = Date.parse(s);
            }
            if (isNaN(t) || t === 0) t = i * 60000;
            const bucketTime = Math.floor(t / tfMs) * tfMs;

            if (!currentBucket || currentBucket._bucketTime !== bucketTime) {
                if (currentBucket) {
                    delete currentBucket._bucketTime;
                    res.push(currentBucket);
                }
                const d = new Date(bucketTime);
                const pad = (n) => String(n).padStart(2, '0');
                const tsStr = `${d.getUTCFullYear()}-${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())} ${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}:00`;
                currentBucket = {
                    timestamp: tsStr,
                    open: b.open,
                    high: b.high,
                    low: b.low,
                    close: b.close,
                    volume: b.volume || 0,
                    footprint: b.footprint ? JSON.parse(JSON.stringify(b.footprint)) : {},
                    _bucketTime: bucketTime
                };
            } else {
                currentBucket.high = Math.max(currentBucket.high, b.high);
                currentBucket.low = Math.min(currentBucket.low, b.low);
                currentBucket.close = b.close;
                currentBucket.volume += (b.volume || 0);
                if (b.footprint && typeof b.footprint === 'object') {
                    if (!currentBucket.footprint) currentBucket.footprint = {};
                    for (const [k, v] of Object.entries(b.footprint)) {
                        if (!currentBucket.footprint[k]) currentBucket.footprint[k] = { bid: 0, ask: 0 };
                        currentBucket.footprint[k].bid += (v.bid || 0);
                        currentBucket.footprint[k].ask += (v.ask || 0);
                    }
                }
            }
        }
        if (currentBucket) {
            delete currentBucket._bucketTime;
            res.push(currentBucket);
        }
        return res.length > 0 ? res : rawBars;
    }

    fetchHistoricalData() {
        const symbol = this.symbol || 'EURUSD';
        const tf = this.timeframe || '1m';
        if (this.showLiquidityHeatmap) {
            this.fetchDepthHistory();
        }
        fetch(`http://localhost:8000/api/v1/history?symbol=${symbol}&timeframe=${tf}&outputsize=2000`)
            .then(res => res.json())
            .then(data => {
                // If a backtest started while this request was in flight, do
                // NOT overwrite the replay chart with live/latest history.
                if (window.isBacktestMode && window.isBacktestMode()) return;
                if (data.status === 'success' && data.bars && data.bars.length > 0) {
                    const shouldFit = (!this.bars || this.bars.length === 0 || this._forceFitNext) && !this.viewport.manualScale;
                    this._forceFitNext = false;
                    const incomingBars = this.resampleBars(data.bars, this.timeframe);

                    // Intelligent reconciliation: Preserve accumulated footprint profiles & live forming candle
                    if (this.bars && this.bars.length > 0 && incomingBars && incomingBars.length > 0) {
                        const tfMs = this.getTimeframeMs(this.timeframe) || 60000;
                        const parseTimeMs = (ts) => {
                            if (!ts) return 0;
                            if (typeof ts === 'number') return ts < 1e11 ? ts * 1000 : ts;
                            let s = String(ts).trim().replace(' ', 'T');
                            if (!s.endsWith('Z') && !s.includes('+')) s += 'Z';
                            const ms = Date.parse(s);
                            return isNaN(ms) ? 0 : ms;
                        };
                        const getBucketKey = (ts) => {
                            const ms = parseTimeMs(ts);
                            return ms > 0 ? (tfMs > 0 ? Math.floor(ms / tfMs) * tfMs : ms) : 0;
                        };

                        const existingMap = new Map();
                        this.bars.forEach(b => {
                            if (b && b.timestamp) {
                                existingMap.set(b.timestamp, b);
                                const bk = getBucketKey(b.timestamp);
                                if (bk > 0) existingMap.set(bk, b);
                            }
                        });

                        incomingBars.forEach((nb, idx) => {
                            const isLast = (idx === incomingBars.length - 1);
                            const nbKey = getBucketKey(nb.timestamp);
                            const ob = existingMap.get(nb.timestamp) || (nbKey > 0 ? existingMap.get(nbKey) : null);
                            if (ob) {
                                // Transfer preserved footprint & microstructure
                                if (ob.footprint && Object.keys(ob.footprint).length > 0) {
                                    nb.footprint = ob.footprint;
                                }
                                if (ob._microstructure) {
                                    nb._microstructure = ob._microstructure;
                                }
                                if (ob._microstructureDirty !== undefined) {
                                    nb._microstructureDirty = ob._microstructureDirty;
                                }

                                if (isLast) {
                                    // Merge live forming candle bounds so live trades & fixed open are not wiped
                                    if (ob.open !== undefined && ob.open !== null && !isNaN(ob.open)) {
                                        nb.open = ob.open;
                                    }
                                    nb.high = Math.max(Number(nb.high) || 0, Number(ob.high) || 0);
                                    nb.low = Math.min(Number(nb.low) || Infinity, Number(ob.low) || Infinity);
                                    if (ob.close != null) nb.close = ob.close;
                                    nb.volume = Math.max(Number(nb.volume) || 0, Number(ob.volume) || 0);
                                    if (ob._tickCount) nb._tickCount = ob._tickCount;
                                }
                            }
                        });

                        // If client already formed a newer candle that server klines lag behind, preserve it
                        const lastExisting = this.bars[this.bars.length - 1];
                        const lastIncoming = incomingBars[incomingBars.length - 1];
                        if (lastExisting && lastIncoming) {
                            const extBucket = getBucketKey(lastExisting.timestamp);
                            const incBucket = getBucketKey(lastIncoming.timestamp);
                            if (extBucket > incBucket) {
                                incomingBars.push(lastExisting);
                            }
                        }
                    }

                    this.bars = incomingBars;
                    this.recalculateIndicators();
                    if (typeof window.updateIndicatorLegend === 'function') {
                        window.updateIndicatorLegend();
                    }
                    if (window.workspaceUIBridgeInstance && typeof window.workspaceUIBridgeInstance.updateActiveTabMetrics === 'function') {
                        window.workspaceUIBridgeInstance.updateActiveTabMetrics();
                    }
                    if (shouldFit) {
                        this.fitToScreen(true);
                    }
                    this.requestRedraw();
                } else {
                    // No real data available — keep existing bars, show status.
                    if (typeof window.setStatus === 'function') {
                        window.setStatus(`No real data for ${symbol} ${tf}. Check MT5 bridge or local store.`, 'error');
                    }
                }
            })
            .catch((err) => {
                if (window.isBacktestMode && window.isBacktestMode()) return;
                if (typeof window.setStatus === 'function') {
                    window.setStatus(`History fetch failed: ${err && err.message ? err.message : err}.`, 'error');
                }
            });
    }

    generateSimulatedHistory() {
        // DEPRECATED — real data sources only. Kept as a no-op to avoid
        // breaking callers that reference it.
    }

    resizeCanvas() {
        if (!this.canvas) return;
        const rect = this.canvas.getBoundingClientRect();
        const w = Math.floor(rect.width || this.canvas.clientWidth || 800);
        const h = Math.floor(rect.height || this.canvas.clientHeight || 450);

        if (w > 0 && h > 0) {
            if (this.canvas.width !== w || this.canvas.height !== h) {
                this.canvas.width = w;
                this.canvas.height = h;
                this.viewport.chartWidth = w;
                this.viewport.chartHeight = h;
                if ((!this.bars || this.bars.length === 0 || !this.viewport.pixelsPerBar || this.viewport.pixelsPerBar <= 0) && this.viewport.autoScale) {
                    this.fitToScreen();
                }
                this.needsRedraw = true;
            }
        }
    }

    setupListeners() {
        if (typeof ResizeObserver !== 'undefined' && this.canvas) {
            this._resizeObserver = new ResizeObserver(() => {
                this.resizeCanvas();
                this.needsRedraw = true;
            });
            this._resizeObserver.observe(this.canvas);
        } else {
            window.addEventListener('resize', () => {
                this.resizeCanvas();
                this.needsRedraw = true;
            });
        }

        window.addEventListener('keydown', (e) => {
            if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'z') {
                this.drawings.commandStack.undo();
            } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'y') {
                this.drawings.commandStack.redo();
            } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'c') {
                this.drawings.copy();
            } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'v') {
                this.drawings.paste();
            }
        });

        this.canvas.addEventListener('mousedown', (e) => {
            const rect = this.canvas.getBoundingClientRect();
            const mouseX = e.clientX - rect.left;
            const mouseY = e.clientY - rect.top;

            // TradingView Price / Time scale dragging
            if (mouseX >= this.plotWidth && mouseY < this.mainPlotHeight) {
                this.interactionState = 'DraggingPriceScale';
                this.startY = e.clientY;
                this.lastY = e.clientY;
                this.startMouseY = mouseY;
                this.startPriceAnchor = this.yToPrice(mouseY);
                this.startPixelsPerPrice = this.viewport.pixelsPerPrice;
                this.viewport.autoScale = false;
                this.viewport.manualScale = true;
                return;
            }
            if (mouseY >= this.mainPlotHeight && mouseX < this.plotWidth) {
                this.interactionState = 'DraggingTimeScale';
                this.startX = e.clientX;
                this.lastX = e.clientX;
                this.startMouseX = mouseX;
                this.startBarAnchor = this.slotAtX(mouseX);
                this.startPixelsPerBar = this.viewport.pixelsPerBar;
                return;
            }

            if (mouseX >= this.plotWidth || mouseY >= this.mainPlotHeight) return;

            const chartCoords = this.screenToChart(mouseX, mouseY);
            const snapped = this.drawings.snapping.snap(chartCoords.barIndex, chartCoords.price, this.bars);

            // Check TP/SL lines for active replay orders
            if (this.replayOrders && this.replayOrders.size > 0) {
                for (const [ticket, order] of this.replayOrders.entries()) {
                    if (order.closed) continue;
                    if (order.tpPrice !== null) {
                        const tpY = this.priceToY(order.tpPrice);
                        if (Math.abs(mouseY - tpY) <= 6) {
                            this.interactionState = 'DraggingOrderLine';
                            this._draggingOrderLine = { ticket, type: 'tp', startPrice: order.tpPrice };
                            return;
                        }
                    }
                    if (order.slPrice !== null) {
                        const slY = this.priceToY(order.slPrice);
                        if (Math.abs(mouseY - slY) <= 6) {
                            this.interactionState = 'DraggingOrderLine';
                            this._draggingOrderLine = { ticket, type: 'sl', startPrice: order.slPrice };
                            return;
                        }
                    }
                }
            }

            if (this.drawings.selectedDrawing) {
                const handles = this.drawings.selectedDrawing.getHandles(this);
                for (let h of handles) {
                    const dist = Math.sqrt(Math.pow(mouseX - h.x, 2) + Math.pow(mouseY - h.y, 2));
                    if (dist <= h.radius + 2) {
                        this.interactionState = 'DraggingHandle';
                        this.draggedHandleId = h.id;
                        this.initialMoveBar = this.drawings.selectedDrawing.startBar;
                        this.initialMovePrice = this.drawings.selectedDrawing.startPrice;
                        this.initialAnchorBar = this.drawings.selectedDrawing.endBar;
                        this.initialAnchorPrice = this.drawings.selectedDrawing.endPrice;
                        return;
                    }
                }
            }

            let clickedOnDrawing = false;
            for (let i = this.drawings.drawings.length - 1; i >= 0; i--) {
                const d = this.drawings.drawings[i];
                if (d.hitTest(mouseX, mouseY, this)) {
                    this.drawings.select(d);
                    this.interactionState = 'MovingDrawing';
                    this.startX = e.clientX;
                    this.startY = e.clientY;
                    this.initialMoveBar = d.startBar;
                    this.initialAnchorBar = d.endBar;
                    this.initialMovePrice = d.startPrice;
                    this.initialAnchorPrice = d.endPrice;
                    clickedOnDrawing = true;
                    break;
                }
            }

            if (!clickedOnDrawing) {
                this.drawings.select(null);
            }

            if (this.activeDrawingTool !== 'cursor') {
                const drawing = this.drawings.createDrawing(this.activeDrawingTool);
                if (drawing) {
                    drawing.initialize(snapped.barIndex, snapped.price);
                    this.drawings.select(drawing);
                    this.interactionState = 'Drawing';
                }
            } else if (!clickedOnDrawing) {
                // Check if user clicked the on-canvas [ 🎯 Recenter Price ] button
                if (this.replayActive && !this.autoAnchorPrice) {
                    const btnW = 124;
                    const btnH = 26;
                    const btnX = this.plotWidth - btnW - 14;
                    const btnY = this.mainPlotHeight - btnH - 12;
                    if (mouseX >= btnX && mouseX <= btnX + btnW && mouseY >= btnY && mouseY <= btnY + btnH) {
                        this.autoAnchorPrice = true;
                        this.anchorToCurrentPrice(true);
                        if (window.ReplayController && typeof window.ReplayController._updateAnchorBtn === 'function') {
                            window.ReplayController._updateAnchorBtn();
                        }
                        return;
                    }
                }

                this.interactionState = 'Panning';
                this.startX = e.clientX;
                this.startY = e.clientY;
                this.startCenterBar = this.viewport.centerBarIndex;
                this.startCenterPrice = this.viewport.centerPrice;
                this.panVelocityX = 0;
                this.panVelocityY = 0;
                this._panHistory = [{ time: performance.now(), x: e.clientX, y: e.clientY }];
                this.viewport.autoScale = false;
                this.viewport.manualScale = true;
                if (this.replayActive) {
                    this.autoAnchorPrice = false;
                    if (window.ReplayController && typeof window.ReplayController._updateAnchorBtn === 'function') {
                        window.ReplayController._updateAnchorBtn();
                    }
                }
            }
        });

        this.canvas.addEventListener('mousemove', (e) => {
            const rect = this.canvas.getBoundingClientRect();
            const mouseX = e.clientX - rect.left;
            const mouseY = e.clientY - rect.top;

            this.crosshairActive = true;
            this.crosshairX = mouseX;
            this.crosshairY = mouseY;
            this.needsRedraw = true; // Crucial: ensures silky smooth 60 FPS crosshair & tooltip tracking

            const chartCoords = this.screenToChart(mouseX, mouseY);
            const snapped = this.drawings.snapping.snap(chartCoords.barIndex, chartCoords.price, this.bars);

            // Cursor style check for hover near TP/SL lines
            let hoverLine = false;
            if (this.interactionState === 'Idle' && this.replayOrders && this.replayOrders.size > 0) {
                for (const [ticket, order] of this.replayOrders.entries()) {
                    if (order.closed) continue;
                    if (order.tpPrice !== null) {
                        const tpY = this.priceToY(order.tpPrice);
                        if (Math.abs(mouseY - tpY) <= 6 && mouseX < this.plotWidth) {
                            hoverLine = true;
                        }
                    }
                    if (order.slPrice !== null) {
                        const slY = this.priceToY(order.slPrice);
                        if (Math.abs(mouseY - slY) <= 6 && mouseX < this.plotWidth) {
                            hoverLine = true;
                        }
                    }
                }
            }

            if (hoverLine) {
                this.canvas.style.cursor = 'ns-resize';
            } else if (this.interactionState === 'Idle') {
                if (mouseX >= this.plotWidth && mouseY < this.mainPlotHeight) {
                    this.canvas.style.cursor = 'ns-resize';
                } else if (mouseY >= this.mainPlotHeight && mouseX < this.plotWidth) {
                    this.canvas.style.cursor = 'ew-resize';
                } else {
                    this.canvas.style.cursor = this.activeDrawingTool !== 'cursor' ? 'crosshair' : '';
                }
            }

            if (this.interactionState === 'DraggingPriceScale') {
                const dy = e.clientY - this.lastY;
                this.lastY = e.clientY;
                const factor = Math.max(0.5, Math.min(1.5, 1.0 - (dy * 0.006)));
                const currentPrice = Math.max(0.0001, Math.abs(this.viewport.centerPrice || 1.0));
                const plotH = Math.max(100, this.mainPlotHeight || 450);
                const minPpp = Math.max(1e-6, plotH / (currentPrice * 10.0));
                const maxPpp = 1e8;
                this.viewport.pixelsPerPrice = Math.max(minPpp, Math.min(this.viewport.pixelsPerPrice * factor, maxPpp));
                if (this.startPriceAnchor !== undefined && this.startPriceAnchor !== null) {
                    const centerY = this.getEffectiveMainPlotHeight() / 2.0;
                    this.viewport.centerPrice = this.startPriceAnchor + (this.startMouseY - centerY) / this.viewport.pixelsPerPrice;
                }
                this.viewport.autoScale = false;
                this.viewport.manualScale = true;
                this.needsRedraw = true;
                return;
            } else if (this.interactionState === 'DraggingTimeScale') {
                const dx = e.clientX - this.lastX;
                this.lastX = e.clientX;
                const factor = Math.max(0.5, Math.min(1.5, 1.0 + (dx * 0.006)));
                const maxBarWidth = this.chartType === 'footprint' ? 180.0 : 120.0;
                this.viewport.pixelsPerBar = Math.max(1.0, Math.min(this.viewport.pixelsPerBar * factor, maxBarWidth));
                if (this.startBarAnchor !== undefined && this.startBarAnchor !== null) {
                    this.viewport.centerBarIndex = this.startBarAnchor - (this.startMouseX - this.plotWidth / 2.0) / this.viewport.pixelsPerBar;
                }
                this.needsRedraw = true;
                return;
            } else if (this.interactionState === 'DraggingOrderLine' && this._draggingOrderLine) {
                const order = this.replayOrders.get(this._draggingOrderLine.ticket);
                if (order) {
                    if (this._draggingOrderLine.type === 'tp') {
                        order.tpPrice = chartCoords.price;
                    } else if (this._draggingOrderLine.type === 'sl') {
                        order.slPrice = chartCoords.price;
                    }
                }
                this.needsRedraw = true;
            } else if (this.interactionState === 'Panning') {
                const deltaX = e.clientX - this.startX;
                const deltaY = e.clientY - this.startY;
                this.viewport.centerBarIndex = this.startCenterBar - deltaX / this.viewport.pixelsPerBar;
                this.viewport.centerPrice = this.startCenterPrice + deltaY / this.viewport.pixelsPerPrice;
                const now = (typeof performance !== 'undefined') ? performance.now() : Date.now();
                if (!this._panHistory) this._panHistory = [];
                this._panHistory.push({ time: now, x: e.clientX, y: e.clientY });
                if (this._panHistory.length > 5) this._panHistory.shift();
                this.needsRedraw = true;
            } else if (this.interactionState === 'Drawing' && this.drawings.selectedDrawing) {
                this.drawings.selectedDrawing.endBar = snapped.barIndex;
                this.drawings.selectedDrawing.endPrice = snapped.price;
                this.needsRedraw = true;
            } else if (this.interactionState === 'DraggingHandle' && this.drawings.selectedDrawing) {
                this.drawings.selectedDrawing.resize(this.draggedHandleId, snapped.barIndex, snapped.price);
                this.needsRedraw = true;
            } else if (this.interactionState === 'MovingDrawing' && this.drawings.selectedDrawing) {
                const startPoint = this.screenToChart(this.startX, this.startY);
                const deltaBar = chartCoords.barIndex - startPoint.barIndex;
                const deltaPrice = chartCoords.price - startPoint.price;
                this.drawings.selectedDrawing.startBar = this.initialMoveBar + deltaBar;
                this.drawings.selectedDrawing.startPrice = this.initialMovePrice + deltaPrice;
                this.drawings.selectedDrawing.endBar = this.initialAnchorBar + deltaBar;
                this.drawings.selectedDrawing.endPrice = this.initialAnchorPrice + deltaPrice;
                this.needsRedraw = true;
            }
        });

        const endInteraction = (e) => {
            const rect = this.canvas.getBoundingClientRect();
            const mouseX = e.clientX - rect.left;
            const mouseY = e.clientY - rect.top;

            if (this.interactionState === 'DraggingOrderLine' && this._draggingOrderLine) {
                const order = this.replayOrders.get(this._draggingOrderLine.ticket);
                if (order && this.onOrderLineUpdate) {
                    this.onOrderLineUpdate(order.ticket, { tp: order.tpPrice, sl: order.slPrice });
                }
                this._draggingOrderLine = null;
            } else if (this.interactionState === 'Drawing' && this.drawings.selectedDrawing) {
                this.drawings.commandStack.execute(new AddDrawingCommand(this.drawings, this.drawings.selectedDrawing));
                this.activeDrawingTool = 'cursor'; 
                document.querySelectorAll('.toolbar-btn').forEach(btn => btn.classList.remove('active'));
                const cursorBtn = document.getElementById('tool-cursor');
                if (cursorBtn) cursorBtn.classList.add('active');

            } else if (this.interactionState === 'MovingDrawing' && this.drawings.selectedDrawing) {
                const endPoint = this.screenToChart(mouseX, mouseY);
                const startPoint = this.screenToChart(this.startX, this.startY);
                const deltaBar = Math.round(endPoint.barIndex - startPoint.barIndex);
                const deltaPrice = endPoint.price - startPoint.price;
                
                this.drawings.selectedDrawing.startBar = this.initialMoveBar;
                this.drawings.selectedDrawing.startPrice = this.initialMovePrice;
                this.drawings.selectedDrawing.endBar = this.initialAnchorBar;
                this.drawings.selectedDrawing.endPrice = this.initialAnchorPrice;

                if (deltaBar !== 0 || deltaPrice !== 0) {
                    this.drawings.commandStack.execute(new MoveDrawingCommand(this.drawings.selectedDrawing, deltaBar, deltaPrice));
                }
            } else if (this.interactionState === 'DraggingHandle' && this.drawings.selectedDrawing) {
                const endPoint = this.screenToChart(mouseX, mouseY);
                this.drawings.commandStack.execute(new ResizeDrawingCommand(
                    this.drawings.selectedDrawing,
                    this.draggedHandleId,
                    this.initialMoveBar,
                    this.initialMovePrice,
                    endPoint.barIndex,
                    endPoint.price
                ));
            }

            if (this.interactionState === 'Panning' && this._panHistory && this._panHistory.length >= 2) {
                const pFirst = this._panHistory[0];
                const pLast = this._panHistory[this._panHistory.length - 1];
                const dt = pLast.time - pFirst.time;
                if (dt > 10 && dt < 250) {
                    const vx = (pLast.x - pFirst.x) / dt;
                    const vy = (pLast.y - pFirst.y) / dt;
                    this.panVelocityX = Math.max(-30, Math.min(30, vx * 12));
                    this.panVelocityY = Math.max(-30, Math.min(30, vy * 12));
                }
                this._panHistory = [];
            }

            this.interactionState = 'Idle';
            this.draggedHandleId = null;
            this.needsRedraw = true;
        };

        this.canvas.addEventListener('mouseup', endInteraction);
        this.canvas.addEventListener('mouseleave', endInteraction);
        // Hide the dynamic crosshair when the cursor leaves the chart area
        // (stale lines/labels must never linger).
        this.canvas.addEventListener('mouseleave', () => {
            this.crosshairActive = false;
            this.needsRedraw = true;
        });
        this.canvas.addEventListener('mouseout', () => {
            this.crosshairActive = false;
            this.needsRedraw = true;
        });

        // Double click right price scale to auto-fit / reset autoScale
        this.canvas.addEventListener('dblclick', (e) => {
            const rect = this.canvas.getBoundingClientRect();
            const mouseX = e.clientX - rect.left;
            if (mouseX >= this.plotWidth) {
                this.viewport.autoScale = true;
                this.viewport.manualScale = false;
                this.fitToScreen(true);
                this.needsRedraw = true;
            }
        });

        this.canvas.addEventListener('wheel', (e) => {
            e.preventDefault();
            const rect = this.canvas.getBoundingClientRect();
            const mouseX = e.clientX - rect.left;
            const mouseY = e.clientY - rect.top;

            // Clamped smooth normalized exponential zoom step (~2-3% per wheel notch)
            const delta = Math.max(-60, Math.min(60, e.deltaY));
            const zoomFactor = Math.exp(-delta * 0.0016);

            const timeAxisTop = this.mainPlotHeight + (this.subpanes.length * this.subpaneHeight);
            const overTimeAxis = mouseY >= timeAxisTop;
            const overPriceAxis = !overTimeAxis && mouseX >= this.plotWidth;

            // TradingView-style independent axis zoom:
            //  - wheel over the bottom time axis  -> horizontal (time) zoom only
            //  - wheel over the right price axis  -> vertical (price) zoom only
            //  - wheel over the plot              -> time zoom; price keeps
            //    autoscaling (or stays fixed after a manual price zoom).
            if (overPriceAxis) {
                const priceAnchor = this.yToPrice(mouseY);
                const currentPrice = Math.max(0.0001, Math.abs(this.viewport.centerPrice || 1.0));
                const plotH = Math.max(100, this.mainPlotHeight || 450);
                const minPpp = Math.max(1e-6, plotH / (currentPrice * 10.0));
                const maxPpp = 1e8;
                this.viewport.pixelsPerPrice = Math.max(minPpp, Math.min(this.viewport.pixelsPerPrice * zoomFactor, maxPpp));
                const centerY = this.getEffectiveMainPlotHeight() / 2.0;
                this.viewport.centerPrice = priceAnchor + (mouseY - centerY) / this.viewport.pixelsPerPrice;
                this.viewport.autoScale = false;
                this.viewport.manualScale = true;
            } else {
                // Time zoom anchored on the display slot under the cursor so
                // the bar under the mouse stays fixed while spacing changes.
                const anchorSlot = this.slotAtX(mouseX);
                const maxBarWidth = this.chartType === 'footprint' ? 180.0 : 120.0;
                this.viewport.pixelsPerBar = Math.max(1.0, Math.min(this.viewport.pixelsPerBar * zoomFactor, maxBarWidth));
                this.viewport.centerBarIndex = anchorSlot - (mouseX - this.plotWidth / 2.0) / this.viewport.pixelsPerBar;
                if (this.viewport.autoScale && !this.viewport.manualScale) {
                    this.runAutoScale();
                }
            }
            this.needsRedraw = true;
        }, { passive: false });

        this.canvas.addEventListener('dblclick', (e) => {
            const rect = this.canvas.getBoundingClientRect();
            const mouseX = e.clientX - rect.left;
            const mouseY = e.clientY - rect.top;

            if (mouseX >= this.plotWidth) return; // Handled by price scale reset above

            if (this.drawings.selectedDrawing && this.drawings.selectedDrawing.type === 'text') {
                if (this.drawings.selectedDrawing.hitTest(mouseX, mouseY, this)) {
                    const input = prompt("Enter text content:", this.drawings.selectedDrawing.text);
                    if (input !== null) {
                        this.drawings.selectedDrawing.text = input;
                        this.needsRedraw = true;
                    }
                    return;
                }
            }
            if (this.replayActive) {
                this.autoAnchorPrice = true;
                this.anchorToCurrentPrice(true);
                if (window.ReplayController && typeof window.ReplayController._updateAnchorBtn === 'function') {
                    window.ReplayController._updateAnchorBtn();
                }
                return;
            }
            this.fitToScreen();
        });
    }

    runAutoScale() {
        if (!this.bars || this.bars.length === 0) return;
        if (this.replayActive && this.autoAnchorPrice) {
            this.anchorToCurrentPrice();
            return;
        }
        // A manual price zoom must never be overwritten by autoscale.
        if (this.viewport.manualScale) return;

        let minIdx = Math.floor(this.xToBar(0));
        let maxIdx = Math.ceil(this.xToBar(this.plotWidth));

        minIdx = Math.max(0, Math.min(this.bars.length - 1, minIdx));
        maxIdx = Math.max(0, Math.min(this.bars.length - 1, maxIdx));

        // Future-data isolation: never autoscale using bars beyond the
        // replay boundary (revealed bars only).
        if (this.replayIndex !== null && this.replayIndex !== undefined) {
            maxIdx = Math.min(maxIdx, this.replayIndex);
        }

        if (minIdx > maxIdx) {
            minIdx = 0;
            maxIdx = (this.replayIndex !== null && this.replayIndex !== undefined)
                ? Math.min(this.replayIndex, this.bars.length - 1)
                : this.bars.length - 1;
        }

        let minPrice = Infinity;
        let maxPrice = -Infinity;

        for (let i = minIdx; i <= maxIdx; i++) {
            const bar = this.bars[i];
            if (!bar) continue;
            const h = Number(bar.high);
            const l = Number(bar.low);
            if (!isNaN(h)) maxPrice = Math.max(maxPrice, h);
            if (!isNaN(l)) minPrice = Math.min(minPrice, l);
        }

        if (isFinite(minPrice) && isFinite(maxPrice)) {
            const spreadEps = (maxPrice > 10.0) ? maxPrice * 0.005 : 0.0020;
            if (minPrice >= maxPrice) {
                minPrice = minPrice - spreadEps;
                maxPrice = maxPrice + spreadEps;
            }
            const priceRange = maxPrice - minPrice || spreadEps;
            const padding = priceRange * 0.10;
            const adjustedMin = minPrice - padding;
            const adjustedMax = maxPrice + padding;
            const plotH = Math.max(100, this.getEffectiveMainPlotHeight());
            this.viewport.centerPrice = (adjustedMin + adjustedMax) / 2.0;
            this.viewport.pixelsPerPrice = plotH / (adjustedMax - adjustedMin);
        }
    }

    animationLoop() {
        if (!this.canvas) return;
        try {
            if (!this._resizeObserver) {
                this.resizeCanvas();
            }
            if (this.viewport.autoScale || (this.replayActive && this.autoAnchorPrice)) {
                this.runAutoScale();
            }
            this.updateVisibleRanges();

            // Display refresh rate tracking (RAF ticks at true monitor refresh rate, ~60 FPS)
            this.rafCount = (this.rafCount || 0) + 1;
            const now = (typeof performance !== 'undefined') ? performance.now() : Date.now();
            if (!this.lastFpsUpdate) this.lastFpsUpdate = now;
            if (now - this.lastFpsUpdate >= 1000) {
                this.fps = Math.round((this.rafCount * 1000) / (now - this.lastFpsUpdate));
                this.rafCount = 0;
                this.lastFpsUpdate = now;
            }

            // Kinetic Panning (Inertia Decay Physics)
            if (Math.abs(this.panVelocityX) > 0.04 || Math.abs(this.panVelocityY) > 0.04) {
                this.viewport.centerBarIndex -= this.panVelocityX / this.viewport.pixelsPerBar;
                this.viewport.centerPrice += this.panVelocityY / this.viewport.pixelsPerPrice;
                this.panVelocityX *= 0.90;
                this.panVelocityY *= 0.90;
                if (Math.abs(this.panVelocityX) <= 0.04) this.panVelocityX = 0;
                if (Math.abs(this.panVelocityY) <= 0.04) this.panVelocityY = 0;
                this.needsRedraw = true;
            }

            if (this.needsRedraw || this.replayActive || this.draggedHandleId || this.isPanning || this.isScaling) {
                const frameStart = (typeof performance !== 'undefined') ? performance.now() : Date.now();
                this.draw();
                this.needsRedraw = false;
                const drawEnd = (typeof performance !== 'undefined') ? performance.now() : Date.now();
                this.frameTimeMs = drawEnd - frameStart;
            }
        } catch (loopErr) {
            console.error('Chart animation loop recovered from error:', loopErr);
            try {
                if (this.ctx) {
                    this.ctx.restore();
                    this.ctx.setTransform(1, 0, 0, 1, 0, 0);
                    this.ctx.globalAlpha = 1.0;
                }
            } catch (_) {}
        } finally {
            this._rafId = requestAnimationFrame(this.animationLoop);
        }
    }

    // Render Manager Pipeline
    draw() {
        const w = this.canvas.width;
        const h = this.canvas.height;

        // Defensive canvas-state reset: never let a leaked globalAlpha /
        // globalCompositeOperation / dash pattern from a previous frame (e.g.
        // a drawing plugin that threw mid-draw) bleed into candle rendering
        // and make the candles look faded.
        this.ctx.globalAlpha = 1.0;
        this.ctx.globalCompositeOperation = 'source-over';
        this.ctx.setTransform(1, 0, 0, 1, 0, 0);

        this.ctx.fillStyle = '#0e1117';
        this.ctx.fillRect(0, 0, w, h);

        this.drawGrid();

        if (!this.bars || this.bars.length === 0) {
            this.ctx.save();
            this.ctx.fillStyle = '#94a3b8';
            this.ctx.font = '600 15px Inter, -apple-system, sans-serif';
            this.ctx.textAlign = 'center';
            this.ctx.textBaseline = 'middle';
            this.ctx.fillText(
                `No Market Data for ${this.symbol || 'Instrument'}`,
                w / 2, h / 2 - 14
            );
            this.ctx.fillStyle = '#64748b';
            this.ctx.font = '12px Inter, -apple-system, sans-serif';
            this.ctx.fillText(
                'Select a local instrument (EURUSD, XAUUSD) or toggle MT5 Bridge ON in the top header.',
                w / 2, h / 2 + 14
            );
            this.ctx.restore();
            this.drawPriceAxis();
            this.drawTimeAxis();
            return;
        }

        if (this.showLiquidityHeatmap) {
            this.drawLiquidityHeatmap();
        }
        this.renderChartType();
        
        // Render Overlay indicators (drawn on top of candles)
        this.drawOverlayIndicators();

        // Trapped Trader Absorption Alerts (Bull/Bear traps)
        if (this.showAbsorptionAlerts !== false) {
            this.drawAbsorptionMarkers();
        }

        // Real-Time Trade Volume Bubbles (Volume Aggression)
        if (this.showVolumeBubbles) {
            this.drawVolumeBubbles();
        }

        // Visible Range Volume Profile (VRVP)
        if (this.showVRVP) {
            this.drawVRVP();
        }

        // Options Gamma Exposure (GEX) & Zero Flip Ray
        if (this.showGEX) {
            this.drawGEXProfile();
        }
        
        // Render Subpane indicators (Volume, RSI, MACD, CVD, EDL below candles)
        this.drawSubpaneIndicators();

        this.drawDrawings();
        this.drawReplayOrders();
        this.drawLivePositions();
        this.drawReplayCutoff();
        // Axes first (their background fill would repaint over the crosshair
        // pills), then the crosshair on top so its labels stay visible.
        this.drawPriceAxis();
        this.drawTimeAxis();
        this.drawCrosshairs();
        this.drawHUD();
        this.drawFollowPriceButton();
    }

    drawReplayCutoff() {
        if (this.replayIndex === null || !this.bars || this.bars.length === 0) return;
        const playheadIndex = Math.min(this.replayIndex, this.bars.length - 1);
        const x = this.barToX(playheadIndex);
        const ctx = this.ctx;

        // Mask the future region to the right of the playhead (opaque dark overlay).
        const maskX = x + this.viewport.pixelsPerBar / 2;
        if (maskX < this.plotWidth) {
            ctx.fillStyle = 'rgba(10, 13, 20, 0.82)';
            ctx.fillRect(maskX, 0, this.plotWidth - maskX, this.mainPlotHeight);
        }

        // Pulsing vertical playhead line.
        const pulseOpacity = 0.5 + 0.45 * Math.sin(Date.now() / 250);
        ctx.strokeStyle = `rgba(124, 178, 255, ${pulseOpacity})`;
        ctx.lineWidth = 2;
        ctx.setLineDash([6, 4]);
        ctx.beginPath();
        ctx.moveTo(x, 0);
        ctx.lineTo(x, this.mainPlotHeight);
        ctx.stroke();
        ctx.setLineDash([]);

        // Small playhead label on top.
        ctx.fillStyle = 'rgba(124, 178, 255, 0.95)';
        ctx.font = '11px -apple-system, Segoe UI, Roboto, sans-serif';
        ctx.textAlign = 'left';
        ctx.fillText('▶ REPLAY', Math.min(x + 8, this.plotWidth - 64), 16);

        // Date indicator at bottom right of the main chart plot area.
        const bar = this.bars[playheadIndex];
        if (bar && bar.timestamp) {
            // ReplayState.current_bar.timestamp is a naive server-side string
            // ("YYYY-MM-DD HH:MM:SS"). Parse it WITHOUT appending 'Z' so the
            // chart label is the exact same wall-clock value as the replay
            // date field — no timezone drift (BUILD_PLAN Step 6).
            let dateStr = String(bar.timestamp).substring(0, 16);
            try {
                const d = new Date(bar.timestamp.replace(' ', 'T'));
                if (!isNaN(d.getTime())) {
                    const day = d.getDate();
                    const mon = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'][d.getMonth()];
                    const hh = String(d.getHours()).padStart(2, '0');
                    const mm = String(d.getMinutes()).padStart(2, '0');
                    dateStr = `${mon} ${day}, ${hh}:${mm}`;
                }
            } catch (e) {}
            ctx.fillStyle = 'rgba(124, 178, 255, 0.85)';
            ctx.font = '10px var(--font-sans)';
            ctx.textAlign = 'right';
            ctx.fillText(`Re: ${dateStr}`, this.plotWidth - 10, this.mainPlotHeight - 10);
        }
    }

    setReplayIndex(idx, prevIdx = null) {
        this.replayIndex = (idx === null || idx < 0) ? null : Math.floor(idx);
        this.replayActive = this.replayIndex !== null;

        // Trigger reveal animation if stepping forward
        if (idx !== null && prevIdx !== null && idx === prevIdx + 1) {
            this._revealAnim = {
                barIdx: idx,
                startTime: Date.now(),
                durationMs: 200
            };
        } else {
            this._revealAnim = null;
        }
    }

    clearReplay() {
        this.replayIndex = null;
        this.replayActive = false;
        this._revealAnim = null;
        if (this.replayOrders) this.replayOrders.clear();
    }

    // ---- Replay Order Line Drawing Systems (MT5-style on chart) ----
    addReplayOrder(ticket, side, entryPrice, tpPrice, slPrice, volume) {
        if (!this.replayOrders) this.replayOrders = new Map();
        this.replayOrders.set(ticket, {
            ticket: ticket,
            side: side,
            entryPrice: Number(entryPrice),
            tpPrice: tpPrice !== null ? Number(tpPrice) : null,
            slPrice: slPrice !== null ? Number(slPrice) : null,
            entryBarIdx: this.replayIndex !== null ? this.replayIndex : this.bars.length - 1,
            volume: Number(volume),
            closed: false,
            exitPrice: null,
            pnl: 0.0
        });
    }

    updateReplayOrderPnL(ticket, currentPrice, side, entryPrice, volume, symbol) {
        if (!this.replayOrders) return;
        const order = this.replayOrders.get(ticket);
        if (order && !order.closed) {
            // Correct contract size / pip calculation matching the Python engine
            const s = (symbol || 'EURUSD').toUpperCase().replace('.M', '').replace('.STD', '');
            let cs = 100000.0;
            if (['US30', 'US500', 'US100', 'UK100', 'DE40', 'JP225', 'NAS100', 'SPX', 'DAX', 'FTSE'].some(x => s.includes(x))) {
                cs = 1.0;
            } else if (['XAU', 'GOLD'].some(x => s.includes(x))) {
                cs = 100.0;
            } else if (['XAG', 'SILVER'].some(x => s.includes(x))) {
                cs = 5000.0;
            } else if (['WTI', 'OIL', 'BRENT'].some(x => s.includes(x))) {
                cs = 1000.0;
            }
            let priceDiff = Number(currentPrice) - Number(order.entryPrice);
            if (order.side === 'SELL') {
                priceDiff = -priceDiff;
            }
            order.pnl = priceDiff * cs * Number(order.volume);
        }
    }

    closeReplayOrder(ticket, exitPrice) {
        if (!this.replayOrders) return;
        const order = this.replayOrders.get(ticket);
        if (order) {
            order.closed = true;
            order.exitPrice = Number(exitPrice);
        }
    }

    drawReplayOrders() {
        if (!this.replayOrders || this.replayOrders.size === 0) return;
        const ctx = this.ctx;
        const currentBar = (this.replayIndex !== null && this.bars && this.bars[this.replayIndex]) ? this.bars[this.replayIndex] : null;

        for (const [ticket, order] of this.replayOrders.entries()) {
            // If in replay mode, do not draw orders whose entry has not yet occurred
            if (this.replayActive && this.replayIndex !== null && order.entryBarIdx > this.replayIndex) {
                continue;
            }

            const entryX = this.barToX(order.entryBarIdx);
            const entryY = this.priceToY(order.entryPrice);
            const isBuy = order.side === 'BUY';
            const arrowCol = isBuy ? '#089981' : '#f23645';

            // Determine if trade is closed at the current replay playhead
            const isClosedNow = order.closed || (this.replayActive && this.replayIndex !== null && order.exitBarIdx !== undefined && this.replayIndex >= order.exitBarIdx);

            if (isClosedNow) {
                const exitBarIdx = (order.exitBarIdx !== undefined && order.exitBarIdx !== null) ? order.exitBarIdx : order.entryBarIdx;
                const exitX = this.barToX(exitBarIdx);
                const exitY = order.exitPrice !== null ? this.priceToY(order.exitPrice) : entryY;

                // Frustum culling: skip if entirely outside viewport
                if (Math.max(entryX, exitX) < -50 || Math.min(entryX, exitX) > this.plotWidth + 50) {
                    continue;
                }

                const win = (order.pnl >= 0);
                const tradeCol = win ? '#089981' : '#f23645';

                // 1. Entry Arrow ▲ / ▼
                ctx.fillStyle = arrowCol;
                ctx.font = 'bold 11px sans-serif';
                ctx.textAlign = 'center';
                ctx.fillText(isBuy ? '▲' : '▼', entryX, isBuy ? entryY + 12 : entryY - 4);

                // Small dot at entry point
                ctx.fillStyle = tradeCol;
                ctx.beginPath();
                ctx.arc(entryX, entryY, 2.5, 0, 2 * Math.PI);
                ctx.fill();

                // 2. Dashed Trade Connecting Line (MT5-style)
                ctx.strokeStyle = win ? 'rgba(8, 153, 129, 0.75)' : 'rgba(242, 54, 69, 0.75)';
                ctx.lineWidth = 1.2;
                ctx.setLineDash([3, 3]);
                ctx.beginPath();
                ctx.moveTo(entryX, entryY);
                ctx.lineTo(exitX, exitY);
                ctx.stroke();
                ctx.setLineDash([]);

                // 3. Exit Marker (✕)
                ctx.strokeStyle = tradeCol;
                ctx.lineWidth = 1.5;
                const sz = 3.5;
                ctx.beginPath();
                ctx.moveTo(exitX - sz, exitY - sz);
                ctx.lineTo(exitX + sz, exitY + sz);
                ctx.moveTo(exitX + sz, exitY - sz);
                ctx.lineTo(exitX - sz, exitY + sz);
                ctx.stroke();

                // 4. Exit PnL Badge Pill (+$XX.XX / -$XX.XX)
                const pnlVal = Number(order.pnl || 0);
                const pnlStr = (pnlVal >= 0 ? '+$' : '-$') + Math.abs(pnlVal).toFixed(2);
                ctx.font = '9px monospace';
                const textW = ctx.measureText(pnlStr).width;
                const pillW = textW + 8;
                const pillH = 13;
                const pillX = exitX + 5;
                const pillY = exitY - pillH / 2;

                ctx.fillStyle = win ? 'rgba(8, 153, 129, 0.88)' : 'rgba(242, 54, 69, 0.88)';
                ctx.beginPath();
                if (ctx.roundRect) ctx.roundRect(pillX, pillY, pillW, pillH, 3);
                else ctx.rect(pillX, pillY, pillW, pillH);
                ctx.fill();

                ctx.fillStyle = '#ffffff';
                ctx.textAlign = 'left';
                ctx.fillText(pnlStr, pillX + 4, pillY + 9.5);
                continue;
            }

            // OPEN / ACTIVE TRADE
            // Entry Arrow ▲ / ▼
            ctx.fillStyle = arrowCol;
            ctx.font = 'bold 12px sans-serif';
            ctx.textAlign = 'center';
            ctx.fillText(isBuy ? '▲' : '▼', entryX, isBuy ? entryY + 13 : entryY - 4);

            // Entry line
            ctx.strokeStyle = isBuy ? 'rgba(8, 153, 129, 0.85)' : 'rgba(242, 54, 69, 0.85)';
            ctx.lineWidth = 1.5;
            ctx.beginPath();
            ctx.moveTo(entryX, entryY);
            ctx.lineTo(this.plotWidth, entryY);
            ctx.stroke();

            // TP line (green dashed)
            if (order.tpPrice !== null && order.tpPrice !== undefined) {
                const tpY = this.priceToY(order.tpPrice);
                ctx.strokeStyle = 'rgba(8, 153, 129, 0.7)';
                ctx.lineWidth = 1;
                ctx.setLineDash([4, 4]);
                ctx.beginPath();
                ctx.moveTo(entryX, tpY);
                ctx.lineTo(this.plotWidth, tpY);
                ctx.stroke();
                ctx.setLineDash([]);
                // TP tag
                ctx.fillStyle = 'rgba(8, 153, 129, 0.2)';
                ctx.fillRect(10, tpY - 7, 28, 14);
                ctx.fillStyle = '#089981';
                ctx.font = '9px monospace';
                ctx.textAlign = 'left';
                ctx.fillText('TP', 16, tpY + 3);
            }

            // SL line (red dashed)
            if (order.slPrice !== null && order.slPrice !== undefined) {
                const slY = this.priceToY(order.slPrice);
                ctx.strokeStyle = 'rgba(242, 54, 69, 0.7)';
                ctx.lineWidth = 1;
                ctx.setLineDash([4, 4]);
                ctx.beginPath();
                ctx.moveTo(entryX, slY);
                ctx.lineTo(this.plotWidth, slY);
                ctx.stroke();
                ctx.setLineDash([]);
                // SL tag
                ctx.fillStyle = 'rgba(242, 54, 69, 0.2)';
                ctx.fillRect(10, slY - 7, 28, 14);
                ctx.fillStyle = '#f23645';
                ctx.font = '9px monospace';
                ctx.textAlign = 'left';
                ctx.fillText('SL', 16, slY + 3);
            }

            // Floating P&L Pill
            let livePnl = order.pnl || 0;
            if (currentBar) {
                const priceDiff = isBuy ? (currentBar.close - order.entryPrice) : (order.entryPrice - currentBar.close);
                const mult = (this.symbol && this.symbol.includes('XAU')) ? 100.0 : 100000.0;
                livePnl = priceDiff * (order.volume || 0.1) * mult;
            }
            const pnlStr = (livePnl >= 0 ? '+$' : '-$') + Math.abs(livePnl).toFixed(2);
            ctx.font = '10px monospace';
            ctx.textAlign = 'right';
            const labelText = `${pnlStr} | ${order.side} ${order.volume} lots`;
            const textWidth = ctx.measureText(labelText).width;
            const rectW = textWidth + 12;
            const rectH = 16;
            const rectX = this.plotWidth - rectW - 10;
            const rectY = entryY - rectH / 2;

            ctx.fillStyle = livePnl >= 0 ? 'rgba(8, 153, 129, 0.92)' : 'rgba(242, 54, 69, 0.92)';
            ctx.beginPath();
            if (ctx.roundRect) ctx.roundRect(rectX, rectY, rectW, rectH, 4);
            else ctx.rect(rectX, rectY, rectW, rectH);
            ctx.fill();

            ctx.fillStyle = '#ffffff';
            ctx.fillText(labelText, rectX + rectW - 6, rectY + 11);
        }
    }

    setLivePositions(positions) {
        this.livePositions = Array.isArray(positions) ? positions : [];
        this.requestRedraw();
    }

    drawLivePositions() {
        if (this.replayActive) return;
        if (!this.livePositions || this.livePositions.length === 0) return;
        const ctx = this.ctx;
        const currentSym = (this.symbol || '').toUpperCase().replace('.M', '').replace('.STD', '').replace('_', '');

        for (const pos of this.livePositions) {
            const posSym = (pos.symbol || '').toUpperCase().replace('.M', '').replace('.STD', '').replace('_', '');
            if (posSym && currentSym && posSym !== currentSym) continue;

            const entryPrice = Number(pos.entryPrice ?? pos.entry_price ?? pos.price_open ?? 0);
            if (isNaN(entryPrice) || entryPrice <= 0) continue;

            const side = (pos.side || (pos.type === 0 ? 'BUY' : 'SELL')).toUpperCase();
            const volume = pos.volume || 0.0;
            const pnl = Number(pos.floatingPnl ?? pos.profit ?? 0.0);
            const ticket = pos.ticket || '';
            const isBuy = side === 'BUY';

            // Entry line across the chart
            const entryY = this.priceToY(entryPrice);
            if (entryY >= 0 && entryY <= this.mainPlotHeight) {
                ctx.save();
                ctx.strokeStyle = isBuy ? 'rgba(8, 153, 129, 0.85)' : 'rgba(242, 54, 69, 0.85)';
                ctx.lineWidth = 1.5;
                ctx.setLineDash([6, 3]);
                ctx.beginPath();
                ctx.moveTo(0, entryY);
                ctx.lineTo(this.plotWidth, entryY);
                ctx.stroke();
                ctx.setLineDash([]);

                // Left Tag: BUY/SELL Vol
                const sideText = `${side} ${volume}`;
                ctx.font = 'bold 10px var(--font-mono, monospace)';
                ctx.textAlign = 'left';
                const tagW = ctx.measureText(sideText).width + 12;
                const tagH = 16;
                const tagX = 10;
                const tagY = entryY - tagH / 2;

                ctx.fillStyle = isBuy ? 'rgba(8, 153, 129, 0.95)' : 'rgba(242, 54, 69, 0.95)';
                ctx.beginPath();
                if (ctx.roundRect) ctx.roundRect(tagX, tagY, tagW, tagH, 3);
                else ctx.rect(tagX, tagY, tagW, tagH);
                ctx.fill();

                ctx.fillStyle = '#ffffff';
                ctx.fillText(sideText, tagX + 6, entryY + 3.5);

                // Right Pill: Entry Price & PnL
                const pnlStr = (pnl >= 0 ? '+' : '') + pnl.toFixed(2);
                const labelText = `${entryPrice.toFixed(entryPrice < 10 ? 5 : 2)} | PnL: $${pnlStr}`;
                ctx.textAlign = 'right';
                const pillW = ctx.measureText(labelText).width + 14;
                const pillH = 18;
                const pillX = this.plotWidth - pillW - 8;
                const pillY = entryY - pillH / 2;

                ctx.fillStyle = pnl >= 0 ? 'rgba(8, 153, 129, 0.92)' : 'rgba(242, 54, 69, 0.92)';
                ctx.beginPath();
                if (ctx.roundRect) ctx.roundRect(pillX, pillY, pillW, pillH, 4);
                else ctx.rect(pillX, pillY, pillW, pillH);
                ctx.fill();

                ctx.fillStyle = '#ffffff';
                ctx.fillText(labelText, pillX + pillW - 7, entryY + 4);

                // SL line if defined
                const sl = Number(pos.sl || pos.stop_loss || 0);
                if (sl > 0) {
                    const slY = this.priceToY(sl);
                    if (slY >= 0 && slY <= this.mainPlotHeight) {
                        ctx.strokeStyle = 'rgba(242, 54, 69, 0.75)';
                        ctx.lineWidth = 1;
                        ctx.setLineDash([4, 4]);
                        ctx.beginPath();
                        ctx.moveTo(0, slY);
                        ctx.lineTo(this.plotWidth, slY);
                        ctx.stroke();
                        ctx.setLineDash([]);

                        ctx.fillStyle = 'rgba(242, 54, 69, 0.2)';
                        ctx.fillRect(10, slY - 7, 30, 14);
                        ctx.fillStyle = '#f23645';
                        ctx.font = '9px var(--font-mono, monospace)';
                        ctx.textAlign = 'left';
                        ctx.fillText('SL', 14, slY + 3);
                    }
                }

                // TP line if defined
                const tp = Number(pos.tp || pos.take_profit || 0);
                if (tp > 0) {
                    const tpY = this.priceToY(tp);
                    if (tpY >= 0 && tpY <= this.mainPlotHeight) {
                        ctx.strokeStyle = 'rgba(8, 153, 129, 0.75)';
                        ctx.lineWidth = 1;
                        ctx.setLineDash([4, 4]);
                        ctx.beginPath();
                        ctx.moveTo(0, tpY);
                        ctx.lineTo(this.plotWidth, tpY);
                        ctx.stroke();
                        ctx.setLineDash([]);

                        ctx.fillStyle = 'rgba(8, 153, 129, 0.2)';
                        ctx.fillRect(10, tpY - 7, 30, 14);
                        ctx.fillStyle = '#089981';
                        ctx.font = '9px var(--font-mono, monospace)';
                        ctx.textAlign = 'left';
                        ctx.fillText('TP', 14, tpY + 3);
                    }
                }

                ctx.restore();
            }
        }
    }

    drawGrid() {
        this.ctx.strokeStyle = 'rgba(255, 255, 255, 0.02)';
        this.ctx.lineWidth = 1.0;

        const indexInterval = this.axisIndexInterval();

        const startSlot = Math.floor(this.slotAtX(0));
        const endSlot = Math.ceil(this.slotAtX(this.plotWidth));

        for (let slot = startSlot - (startSlot % indexInterval); slot <= endSlot; slot += indexInterval) {
            const x = this.slotToX(slot);
            if (x > 0 && x < this.plotWidth) {
                this.ctx.beginPath();
                this.ctx.moveTo(x, 0);
                this.ctx.lineTo(x, this.mainPlotHeight);
                this.ctx.stroke();
            }
        }

        const minPrice = this.yToPrice(this.mainPlotHeight);
        const maxPrice = this.yToPrice(0);
        const priceRange = maxPrice - minPrice;

        const targetLinesCount = 8;
        const rawStep = priceRange / targetLinesCount;
        const orderOfMagnitude = Math.pow(10, Math.floor(Math.log10(rawStep || 0.001)));
        const normalizedStep = (rawStep / orderOfMagnitude) || 1.0;
        let multiplier = 1;
        if (normalizedStep < 1.5) multiplier = 1;
        else if (normalizedStep < 3.5) multiplier = 2;
        else if (normalizedStep < 7.5) multiplier = 5;
        else multiplier = 10;
        const step = multiplier * orderOfMagnitude;

        const firstLinePrice = Math.ceil(minPrice / step) * step;
        for (let p = firstLinePrice; p <= maxPrice; p += step) {
            const y = this.priceToY(p);
            if (y > 0 && y < this.mainPlotHeight) {
                this.ctx.beginPath();
                this.ctx.moveTo(0, y);
                this.ctx.lineTo(this.plotWidth, y);
                this.ctx.stroke();
            }
        }
    }

    drawCandlesticks() {
        if (!this.bars || this.bars.length === 0) return;

        let minIdx = Math.floor(this.xToBar(0)) - 50;
        let maxIdx = Math.ceil(this.xToBar(this.plotWidth)) + 50;

        if (this.replayIndex !== null) {
            maxIdx = Math.min(maxIdx, this.replayIndex);
        }

        minIdx = Math.max(0, Math.min(this.bars.length - 1, minIdx));
        maxIdx = Math.max(0, Math.min(this.bars.length - 1, maxIdx));

        if (minIdx > maxIdx) {
            return;
        }

        let scaleY = 1.0;
        if (this._revealAnim) {
            const elapsed = Date.now() - this._revealAnim.startTime;
            if (elapsed < this._revealAnim.durationMs) {
                scaleY = elapsed / this._revealAnim.durationMs;
            } else {
                this._revealAnim = null;
            }
        }

        for (let i = minIdx; i <= maxIdx; i++) {
            const bar = this.bars[i];
            if (!bar) continue;

            const open = Number(bar.open);
            const high = Number(bar.high);
            const low = Number(bar.low);
            const close = Number(bar.close);

            if (isNaN(open) || isNaN(high) || isNaN(low) || isNaN(close)) continue;
            // Defensive: drop structurally invalid candles instead of letting
            // them render as giant bars (open/close outside high/low range).
            if (high < Math.max(open, close)) continue;
            if (low > Math.min(open, close)) continue;
            if (high < low) continue;

            // Pathological flat sequence (Dukascopy gap-fill) -> excluded from
            // the display sequence entirely (zero width, no band). The raw bar
            // stays in place so chronology and real timestamps are preserved;
            // isolated quiet candles (gap flag absent/false) render normally.
            if (bar.gap) {
                continue;
            }

            const x = this.barToX(i);
            const w = Math.max(1, this.viewport.pixelsPerBar - 2);

            let renderClose = close;
            let renderHigh = high;
            let renderLow = low;

            if (this._revealAnim && this._revealAnim.barIdx === i) {
                renderClose = open + (close - open) * scaleY;
                renderHigh = open + (high - open) * scaleY;
                renderLow = open + (low - open) * scaleY;
            }

            let yOpen = this.priceToY(open);
            let yClose = this.priceToY(renderClose);
            let yHigh = this.priceToY(renderHigh);
            let yLow = this.priceToY(renderLow);

            if (isNaN(x) || isNaN(yOpen) || isNaN(yClose) || isNaN(yHigh) || isNaN(yLow)) continue;

            // Enforce minimum wick visibility: at least 4px total wick height
            if (Math.abs(yLow - yHigh) < 4) {
                const centerY = (yHigh + yLow) / 2;
                yHigh = centerY - 2;
                yLow = centerY + 2;
            }

            const isBullish = close >= open;
            const color = isBullish ? '#089981' : '#f23645';

            this.ctx.strokeStyle = color;
            this.ctx.lineWidth = 1.2;
            this.ctx.beginPath();
            this.ctx.moveTo(x, yHigh);
            this.ctx.lineTo(x, yLow);
            this.ctx.stroke();

            const bodyHeight = Math.max(2, Math.abs(yClose - yOpen));
            this.ctx.fillStyle = color;
            this.ctx.fillRect(x - w / 2, Math.min(yOpen, yClose), w, bodyHeight);
        }
    }

    setChartType(type) {
        this.chartType = type || 'candles';
        if (typeof localStorage !== 'undefined') {
            try { localStorage.setItem('trustledger_active_chart_type', this.chartType); } catch (e) {}
        }
        if (this.chartType === 'footprint') {
            const plotW = Math.max(100, this.plotWidth);
            this.viewport.pixelsPerBar = Math.max(48.0, Math.min(68.0, plotW / 18.0));
            if (this.bars && this.bars.length > 0) {
                // Focus on the rightmost (recent) bars with a clean 4-bar future margin
                this.viewport.centerBarIndex = (this.bars.length - 1) - (plotW / 2) / this.viewport.pixelsPerBar + this.viewport.futureMargin;
            }
            if (this.viewport.autoScale) {
                this.runAutoScale();
            }
        }
        this.requestRedraw();
    }

    setFootprintMode(mode) {
        const validModes = ['bid_ask', 'delta', 'volume_profile'];
        if (validModes.includes(mode)) {
            this.footprintMode = mode;
            if (typeof localStorage !== 'undefined') {
                try { localStorage.setItem('trustledger_footprint_mode', mode); } catch (e) {}
            }
            this.requestRedraw();
        }
    }

    _getVisibleBarRange() {
        let minIdx = Math.floor(this.xToBar(0)) - 50;
        let maxIdx = Math.ceil(this.xToBar(this.plotWidth)) + 50;
        if (this.replayIndex !== null) {
            maxIdx = Math.min(maxIdx, this.replayIndex);
        }
        minIdx = Math.max(0, Math.min(this.bars.length - 1, minIdx));
        maxIdx = Math.max(0, Math.min(this.bars.length - 1, maxIdx));
        return [minIdx, maxIdx];
    }

    renderChartType() {
        switch (this.chartType) {
            case 'bars':
                this.drawBarChart();
                break;
            case 'hollow':
                this.drawHollowCandles();
                break;
            case 'volume_candles':
                this.drawVolumeCandles();
                break;
            case 'line':
                this.drawLineChart(false);
                break;
            case 'line_markers':
                this.drawLineChart(true);
                break;
            case 'step_line':
                this.drawStepLineChart();
                break;
            case 'area':
                this.drawAreaChart();
                break;
            case 'hlc_area':
                this.drawHlcAreaChart();
                break;
            case 'baseline':
                this.drawBaselineChart();
                break;
            case 'columns':
                this.drawColumnsChart();
                break;
            case 'high_low':
                this.drawHighLowChart();
                break;
            case 'heikin_ashi':
                this.drawHeikinAshiChart();
                break;
            case 'renko':
                this.drawRenkoChart();
                break;
            case 'footprint':
                this.drawFootprintChart();
                break;
            case 'candles':
            default:
                this.drawCandlesticks();
                break;
        }
    }

    drawFootprintChart() {
        if (!this.bars || this.bars.length === 0) return;
        const [minIdx, maxIdx] = this._getVisibleBarRange();
        if (minIdx > maxIdx) return;

        const ctx = this.ctx;
        const pixelsPerBar = this.viewport.pixelsPerBar;

        // 3-Tier Semantic Zoom (LOD) - Clean-room Sierra Chart / Rea benchmark
        // LOD 0 (< 16px): Candlesticks + POC line only (bypasses all rungs & text)
        // LOD 1 (16px <= pixelsPerBar < 38px): Colored delta/profile rungs, but zero ctx.fillText strings
        // LOD 2 (>= 38px): Full numerical Bid x Ask / Delta text chips
        const lod = (pixelsPerBar < 16) ? 0 : (pixelsPerBar < 38 ? 1 : 2);
        if (lod === 0) {
            this.drawCandlesticks();
            return;
        }

        // Ensure cumulative delta and microstructure cache are calculated
        this._computeCumulativeDelta();

        const footprintPlotHeight = this.getEffectiveMainPlotHeight();
        const candleWidth = Math.max(14, Math.min(140, pixelsPerBar - (lod === 1 ? 4 : 14)));
        const spineWidth = Math.max(2, Math.min(6, pixelsPerBar > 30 ? 6 : 3));
        const fmt = n => {
            const abs = Math.abs(n);
            if (abs >= 1000000) return (n / 1000000).toFixed(1) + 'M';
            if (abs >= 1000) return (n / 1000).toFixed(1) + 'K';
            return String(Math.round(n));
        };

        // --- 1. RENDER CANDLES & FOOTPRINT CLUSTERS ---
        ctx.save();
        try {
            // Clip to main price plot area so numbers never bleed offscreen or into headers/footers
            ctx.beginPath();
            ctx.rect(0, 0, this.plotWidth, footprintPlotHeight);
            ctx.clip();

            for (let i = minIdx; i <= maxIdx; i++) {
                const bar = this.bars[i];
                if (!bar || bar.gap) continue;

                const open = Number(bar.open), high = Number(bar.high), low = Number(bar.low), close = Number(bar.close);
                if (isNaN(open) || isNaN(high) || isNaN(low) || isNaN(close) || high < low) continue;

                const xCenter = this.barToX(i);
                const xLeft = xCenter - candleWidth / 2;
                const xRight = xCenter + candleWidth / 2;

                // Strict boundary check: Never render bars that are completely offscreen
                if (xRight < 0 || xLeft > this.plotWidth) continue;

                const yHigh = this.priceToY(high);
                const yLow = this.priceToY(low);
                const yOpen = this.priceToY(open);
                const yClose = this.priceToY(close);

                const isBullish = close >= open;
                // Institutional color scheme: Pine Green for Bullish, Crimson Rose for Bearish
                const spineColor = isBullish ? '#10b981' : '#f43f5e';

                // 1.1 Central Candlestick & Continuous Wick (Sierra Chart / Exocharts Standard)
                ctx.strokeStyle = spineColor;
                ctx.lineWidth = 1.4;
                ctx.beginPath();
                ctx.moveTo(xCenter, yHigh);
                ctx.lineTo(xCenter, yLow);
                ctx.stroke();

                // Translucent Candle Body Enclosure
                const bodyY = Math.min(yOpen, yClose);
                const bodyH = Math.max(3, Math.abs(yClose - yOpen));
                ctx.fillStyle = isBullish ? 'rgba(16, 185, 129, 0.08)' : 'rgba(244, 63, 94, 0.08)';
                ctx.fillRect(xLeft, bodyY, candleWidth, bodyH);
                ctx.strokeStyle = isBullish ? 'rgba(16, 185, 129, 0.40)' : 'rgba(244, 63, 94, 0.40)';
                ctx.lineWidth = 1.0;
                ctx.strokeRect(xLeft, bodyY, candleWidth, bodyH);

                // Left Open / Close bracket accents
                ctx.fillStyle = spineColor;
                ctx.fillRect(xLeft, bodyY, 3, bodyH);

                // Retrieve Microstructure state
                const ms = this._calculateFootprintMicrostructure(bar);
                if (!ms || ms.rungs.length === 0) continue;

                // 1.2 Unfinished Auction Identification (Poor Highs / Lows)
                if (this.showUnfinishedAuctions) {
                    if (ms.unfinishedHigh) {
                        ctx.font = '700 8px "JetBrains Mono", monospace';
                        ctx.textAlign = 'center';
                        ctx.fillStyle = '#f43f5e';
                        ctx.fillText('✕ UNF', xCenter, yHigh - 5);
                    }
                    if (ms.unfinishedLow) {
                        ctx.font = '700 8px "JetBrains Mono", monospace';
                        ctx.textAlign = 'center';
                        ctx.fillStyle = '#10b981';
                        ctx.fillText('✕ UNF', xCenter, yLow + 11);
                    }
                }

                // 1.3 Stacked Imbalance Aggression Zones (Forward-projected bands)
                if (this.showStackedZones) {
                    if (ms.stackedBuyZones && ms.stackedBuyZones.length > 0) {
                        ms.stackedBuyZones.forEach(z => {
                            const yT = this.priceToY(z.priceHigh);
                            const yB = this.priceToY(z.priceLow);
                            const zH = Math.max(4, Math.abs(yB - yT));
                            const zY = Math.min(yT, yB);

                            ctx.save();
                            ctx.fillStyle = 'rgba(16, 185, 129, 0.14)';
                            ctx.fillRect(xCenter, zY, Math.min(this.plotWidth - xCenter, pixelsPerBar * 4), zH);
                            ctx.strokeStyle = 'rgba(16, 185, 129, 0.60)';
                            ctx.lineWidth = 1.0;
                            ctx.setLineDash([3, 2]);
                            ctx.strokeRect(xCenter, zY, Math.min(this.plotWidth - xCenter, pixelsPerBar * 4), zH);
                            ctx.restore();
                        });
                    }
                    if (ms.stackedSellZones && ms.stackedSellZones.length > 0) {
                        ms.stackedSellZones.forEach(z => {
                            const yT = this.priceToY(z.priceHigh);
                            const yB = this.priceToY(z.priceLow);
                            const zH = Math.max(4, Math.abs(yB - yT));
                            const zY = Math.min(yT, yB);

                            ctx.save();
                            ctx.fillStyle = 'rgba(244, 63, 94, 0.14)';
                            ctx.fillRect(xCenter, zY, Math.min(this.plotWidth - xCenter, pixelsPerBar * 4), zH);
                            ctx.strokeStyle = 'rgba(244, 63, 94, 0.60)';
                            ctx.lineWidth = 1.0;
                            ctx.setLineDash([3, 2]);
                            ctx.strokeRect(xCenter, zY, Math.min(this.plotWidth - xCenter, pixelsPerBar * 4), zH);
                            ctx.restore();
                        });
                    }
                }

                // 1.4 Centered Cluster Canvas Area
                const clusterLeft = xLeft + 3;
                const clusterWidth = candleWidth - 3;
                const xMid = xCenter;
                const halfWidth = candleWidth / 2;
                const rungStep = this._getFootprintRungStep(low, high);

                // 1.5 Draw Horizontal Price Rungs per Footprint Mode
                ms.rungs.forEach(r => {
                    const yTop = this.priceToY(r.price + rungStep / 2);
                    const yBottom = this.priceToY(r.price - rungStep / 2);
                    const actualH = Math.abs(yBottom - yTop);
                    const rungH = Math.max(actualH, 3);
                    const yRung = Math.min(yTop, yBottom);

                    // Skip rungs outside visible wick area
                    if (yRung + rungH < yHigh - 3 || yRung > yLow + 3) return;

                    const isPOC = (r.key === ms.pocKey);
                    // Legibility gate (Sierra Chart benchmark): suppress text if rung height < 11px
                    const showText = (lod === 2 && actualH >= 11);

                    if (this.footprintMode === 'delta') {
                        // --- MODE 2: DELTA FOOTPRINT ---
                        const delta = r.delta;
                        const deltaBarW = Math.max(0, Math.min(halfWidth - 3, (Math.abs(delta) / ms.maxDeltaMagnitude) * (halfWidth - 3)));

                        if (delta > 0) {
                            ctx.fillStyle = 'rgba(16, 185, 129, 0.30)';
                            ctx.fillRect(xMid, yRung + 1, deltaBarW, rungH - 2);
                        } else if (delta < 0) {
                            ctx.fillStyle = 'rgba(244, 63, 94, 0.30)';
                            ctx.fillRect(xMid - deltaBarW, yRung + 1, deltaBarW, rungH - 2);
                        }

                        // Center divider
                        ctx.fillStyle = 'rgba(255, 255, 255, 0.12)';
                        ctx.fillRect(xMid - 0.5, yRung + 1, 1, rungH - 2);

                        if (showText) {
                            const fontSize = Math.min(10, Math.max(8, Math.floor(actualH - 3)));
                            ctx.font = `600 ${fontSize}px "JetBrains Mono", monospace`;
                            ctx.textBaseline = 'middle';
                            ctx.textAlign = 'center';

                            if (delta > 0) {
                                ctx.fillStyle = '#10b981';
                                ctx.fillText(`+${fmt(delta)}`, xMid, yRung + rungH / 2);
                            } else if (delta < 0) {
                                ctx.fillStyle = '#f43f5e';
                                ctx.fillText(fmt(delta), xMid, yRung + rungH / 2);
                            } else {
                                ctx.fillStyle = '#64748b';
                                ctx.fillText('0', xMid, yRung + rungH / 2);
                            }
                        }

                    } else if (this.footprintMode === 'volume_profile') {
                        // --- MODE 3: VOLUME PROFILE FOOTPRINT ---
                        const volBarW = Math.max(2, Math.min(clusterWidth - 4, (r.total / ms.maxRungVol) * (clusterWidth - 4)));

                        if (isPOC) {
                            ctx.fillStyle = 'rgba(234, 179, 8, 0.35)'; // Gold for POC
                        } else {
                            ctx.fillStyle = isBullish ? 'rgba(59, 130, 246, 0.28)' : 'rgba(168, 85, 247, 0.28)';
                        }
                        ctx.fillRect(clusterLeft + 2, yRung + 1, volBarW, rungH - 2);

                        if (showText) {
                            const fontSize = Math.min(10, Math.max(8, Math.floor(actualH - 3)));
                            ctx.font = `600 ${fontSize}px "JetBrains Mono", monospace`;
                            ctx.textBaseline = 'middle';
                            ctx.textAlign = 'left';
                            ctx.fillStyle = isPOC ? '#fbbf24' : '#f0f2f5';
                            ctx.fillText(fmt(r.total), clusterLeft + 6, yRung + rungH / 2);
                        }

                    } else {
                        // --- MODE 1: BID x ASK (DEFAULT INSTITUTIONAL) ---
                        const bid = r.bid;
                        const ask = r.ask;
                        const bidBarW = Math.max(0, Math.min(halfWidth - 3, (bid / ms.maxRungVol) * (halfWidth - 3)));
                        const askBarW = Math.max(0, Math.min(halfWidth - 3, (ask / ms.maxRungVol) * (halfWidth - 3)));

                        // Bid background bar
                        ctx.fillStyle = isBullish ? 'rgba(16, 185, 129, 0.18)' : 'rgba(244, 63, 94, 0.18)';
                        ctx.fillRect(xMid - bidBarW, yRung + 1, bidBarW, rungH - 2);

                        // Ask background bar
                        ctx.fillStyle = isBullish ? 'rgba(16, 185, 129, 0.28)' : 'rgba(244, 63, 94, 0.28)';
                        ctx.fillRect(xMid, yRung + 1, askBarW, rungH - 2);

                        // Center divider
                        ctx.fillStyle = 'rgba(255, 255, 255, 0.12)';
                        ctx.fillRect(xMid - 0.5, yRung + 1, 1, rungH - 2);

                        // Diagonal Imbalance Highlighting (Electric Magenta for aggressive sell, Electric Cyan for aggressive buy)
                        if (r.isSellImbalance) {
                            ctx.fillStyle = 'rgba(236, 72, 153, 0.25)';
                            ctx.fillRect(xLeft, yRung + 1, halfWidth - 2, rungH - 2);
                        }
                        if (r.isBuyImbalance) {
                            ctx.fillStyle = 'rgba(0, 229, 255, 0.25)';
                            ctx.fillRect(xMid + 2, yRung + 1, halfWidth - 2, rungH - 2);
                        }

                        if (showText) {
                            const fontSize = Math.min(10, Math.max(8, Math.floor(actualH - 3)));
                            ctx.font = `600 ${fontSize}px "JetBrains Mono", monospace`;
                            ctx.textBaseline = 'middle';
                            const textY = yRung + rungH / 2;

                            // Bid Volume (Left half: aligned right towards center)
                            ctx.textAlign = 'right';
                            ctx.fillStyle = r.isSellImbalance ? '#ec4899' : '#cbd5e1';
                            ctx.fillText(fmt(bid), xMid - 4, textY);

                            // Ask Volume (Right half: aligned left away from center)
                            ctx.textAlign = 'left';
                            ctx.fillStyle = r.isBuyImbalance ? '#00e5ff' : '#cbd5e1';
                            ctx.fillText(fmt(ask), xMid + 4, textY);
                        }
                    }

                    // Point of Control (POC) Highlight: Outlined in Gold
                    if (isPOC) {
                        ctx.strokeStyle = '#eab308';
                        ctx.lineWidth = 1.5;
                        ctx.strokeRect(xLeft - 1, yRung, candleWidth + 2, rungH);
                    }
                });
            }
        } finally {
            ctx.restore();
        }

        // --- 2. BAR STATISTICS SUMMARY FOOTER MATRIX (SIERRA / QUANTOWER STYLE) ---
        if (this.showBarStats && lod === 2) {
            const tableTop = footprintPlotHeight;
            const tableH = this.mainPlotHeight - tableTop;
            const headerW = 75;

            // Background surface
            ctx.fillStyle = '#131722';
            ctx.fillRect(0, tableTop, this.plotWidth, tableH);

            // Divider line separating price canvas and statistics matrix
            ctx.strokeStyle = '#282c37';
            ctx.lineWidth = 1.2;
            ctx.beginPath();
            ctx.moveTo(0, tableTop);
            ctx.lineTo(this.plotWidth, tableTop);
            ctx.stroke();

            // Row positions
            const yDelta = tableTop + 14;
            const yDeltaPct = tableTop + 28;
            const yMinMax = tableTop + 42;
            const yCvd = tableTop + 56;
            const yVol = tableTop + 68;

            // Left Header Column
            ctx.fillStyle = '#161922';
            ctx.fillRect(0, tableTop, headerW, tableH);
            ctx.strokeStyle = '#282c37';
            ctx.beginPath();
            ctx.moveTo(headerW, tableTop);
            ctx.lineTo(headerW, this.mainPlotHeight);
            ctx.stroke();

            ctx.font = '700 9px "JetBrains Mono", monospace';
            ctx.textAlign = 'left';
            ctx.textBaseline = 'middle';
            ctx.fillStyle = '#64748b';
            ctx.fillText('DELTA', 8, yDelta);
            ctx.fillText('DELTA %', 8, yDeltaPct);
            ctx.fillText('MIN/MAX', 8, yMinMax);
            ctx.fillText('CUM. DELTA', 8, yCvd);
            ctx.fillText('VOLUME', 8, yVol);

            // Render columns for each visible bar
            for (let i = minIdx; i <= maxIdx; i++) {
                const bar = this.bars[i];
                if (!bar || bar.gap) continue;
                const xCenter = this.barToX(i);
                if (xCenter < headerW || xCenter > this.plotWidth) continue;

                // Subtle vertical column divider
                ctx.strokeStyle = 'rgba(255, 255, 255, 0.05)';
                ctx.lineWidth = 1.0;
                ctx.beginPath();
                ctx.moveTo(xCenter + candleWidth / 2, tableTop);
                ctx.lineTo(xCenter + candleWidth / 2, this.mainPlotHeight);
                ctx.stroke();

                const ms = this._calculateFootprintMicrostructure(bar);
                if (!ms) continue;

                const delta = ms.barDelta;
                const deltaColor = delta >= 0 ? '#10b981' : '#f43f5e';

                ctx.font = '600 9.5px "JetBrains Mono", monospace';
                ctx.textAlign = 'center';
                ctx.textBaseline = 'middle';

                // Row 1: Delta
                ctx.fillStyle = deltaColor;
                ctx.fillText(delta >= 0 ? `+${fmt(delta)}` : fmt(delta), xCenter, yDelta);

                // Row 2: Delta %
                ctx.fillStyle = deltaColor;
                ctx.fillText(`${delta >= 0 ? '+' : ''}${ms.deltaPercent.toFixed(1)}%`, xCenter, yDeltaPct);

                // Row 3: Min / Max
                ctx.fillStyle = '#94a3b8';
                ctx.fillText(`${fmt(bar.maxDelta || 0)}/${fmt(bar.minDelta || 0)}`, xCenter, yMinMax);

                // Row 4: Cumulative Delta (Session CVD)
                const cvd = bar.cumDelta || 0;
                ctx.fillStyle = cvd >= 0 ? '#10b981' : '#f43f5e';
                ctx.fillText(cvd >= 0 ? `+${fmt(cvd)}` : fmt(cvd), xCenter, yCvd);

                // Row 5: Total Volume
                ctx.fillStyle = '#f0f2f5';
                ctx.fillText(fmt(ms.barTotalVolume), xCenter, yVol);
            }
        }
    }

    // --- REAL-TIME ORDERBOOK LIQUIDITY HEATMAP METHODS ---
    setAllowSyntheticFallback(allowed) {
        this.allowSyntheticFallback = !!allowed;
        if (typeof localStorage !== 'undefined') {
            try { localStorage.setItem('trustledger_allow_synthetic', this.allowSyntheticFallback ? 'true' : 'false'); } catch (e) {}
        }
        this.requestRedraw();
    }

    fetchDepthHistory(force = false) {
        const symbol = this.symbol || 'BTCUSDT';
        // Fetch up to 4000 snapshots to cover ~1-2 hours of history at ~2s recording interval
        const url = `http://localhost:8000/api/v1/market/depth/history?symbol=${encodeURIComponent(symbol)}&limit=4000`;
        fetch(url)
            .then(res => res.json())
            .then(data => {
                if (data && data.status === 'success' && Array.isArray(data.snapshots)) {
                    if (!this.depthRingBuffer) this.depthRingBuffer = [];
                    const existingTs = new Set(this.depthRingBuffer.map(s => s.timestamp));
                    const newSnaps = [];
                    for (const snap of data.snapshots) {
                        const ts = snap.timestamp;
                        if (!existingTs.has(ts)) {
                            newSnaps.push({
                                timestamp: ts,
                                bids: snap.bids,
                                asks: snap.asks
                            });
                        }
                    }
                    if (newSnaps.length > 0) {
                        this.depthRingBuffer = newSnaps.concat(this.depthRingBuffer)
                            .sort((a, b) => a.timestamp - b.timestamp)
                            .slice(-4000);
                        this.requestRedraw();
                    }
                }
            })
            .catch(err => {
                console.warn('Depth history fetch warning:', err);
            });
    }

    setHeatmapEnabled(enabled) {
        this.showLiquidityHeatmap = !!enabled;
        if (typeof localStorage !== 'undefined') {
            try { localStorage.setItem('trustledger_heatmap_enabled', this.showLiquidityHeatmap ? 'true' : 'false'); } catch (e) {}
        }
        if (this.showLiquidityHeatmap) {
            this.fetchDepthHistory(true);
        }
        this.requestRedraw();
    }

    setHeatmapPalette(palette) {
        const valid = ['deepcharts_thermal', 'obsidian_gold', 'inferno', 'cyberpunk'];
        if (valid.includes(palette)) {
            this.heatmapPalette = palette;
            if (typeof localStorage !== 'undefined') {
                try { localStorage.setItem('trustledger_heatmap_palette', palette); } catch (e) {}
            }
            this.requestRedraw();
        }
    }

    setHeatmapOpacity(opacity) {
        const val = parseFloat(opacity);
        if (!isNaN(val) && val >= 0.1 && val <= 1.0) {
            this.heatmapOpacity = val;
            if (typeof localStorage !== 'undefined') {
                try { localStorage.setItem('trustledger_heatmap_opacity', String(val)); } catch (e) {}
            }
            this.requestRedraw();
        }
    }

    _ensureHistoricalDepth() {
        if (!this.allowSyntheticFallback) return;
        if (!this.bars || this.bars.length === 0) return;
        if (this.depthRingBuffer && this.depthRingBuffer.length >= 40) return;

        const [minIdx, maxIdx] = this._getVisibleBarRange();
        if (minIdx > maxIdx) return;

        let minPrice = Infinity, maxPrice = -Infinity;
        for (let i = minIdx; i <= maxIdx; i++) {
            const b = this.bars[i];
            if (!b) continue;
            minPrice = Math.min(minPrice, Number(b.low));
            maxPrice = Math.max(maxPrice, Number(b.high));
        }
        if (!isFinite(minPrice) || !isFinite(maxPrice)) return;

        const rungStep = this._getFootprintRungStep(minPrice, maxPrice);
        const quantizedMin = Math.floor(minPrice / rungStep) * rungStep;
        const quantizedMax = Math.ceil(maxPrice / rungStep) * rungStep;

        // Establish persistent structural liquidity walls (Support/Resistance & Round Numbers)
        // These stay at fixed absolute prices across time, forming horizontal bands just like DeepCharts!
        const persistentWalls = [];
        for (let p = quantizedMin; p <= quantizedMax; p += rungStep * 2) {
            const isRound = Math.abs(p % (rungStep * 8)) < rungStep * 0.5;
            const isMajor = Math.abs(p % (rungStep * 16)) < rungStep * 0.5;
            if (isMajor || isRound || Math.abs(p - minPrice) < rungStep * 2 || Math.abs(p - maxPrice) < rungStep * 2) {
                const wallSize = isMajor ? 180.0 : (isRound ? 95.0 : 45.0);
                persistentWalls.push({ price: p, baseSize: wallSize });
            }
        }

        const synthetic = [];
        for (let i = minIdx; i <= maxIdx; i += 2) {
            const bar = this.bars[i];
            if (!bar || bar.gap) continue;
            const mid = (Number(bar.open) + Number(bar.close)) / 2;
            const ts = bar.timestamp ? new Date(bar.timestamp.replace(' ', 'T') + 'Z').getTime() : (Date.now() - (this.bars.length - i) * 60000);

            const bids = [];
            const asks = [];

            // Add persistent walls with minor time variance
            persistentWalls.forEach(w => {
                const variance = 1.0 + 0.12 * Math.sin(w.price * 100 + i * 0.3);
                const s = Math.round(w.baseSize * variance);
                if (w.price <= mid) {
                    bids.push([w.price, s]);
                } else {
                    asks.push([w.price, s]);
                }
            });

            // Add dynamic near-the-money liquidity (10 levels above/below current mid)
            for (let lvl = 1; lvl <= 10; lvl++) {
                const pBid = mid - (lvl * rungStep);
                const pAsk = mid + (lvl * rungStep);
                const sBid = Math.round(20.0 * (1.0 + Math.log(1 + lvl) * 0.5));
                const sAsk = Math.round(20.0 * (1.0 + Math.log(1 + lvl) * 0.5));
                bids.push([pBid, sBid]);
                asks.push([pAsk, sAsk]);
            }

            synthetic.push({ timestamp: ts, bids, asks });
        }

        if (!this.depthRingBuffer) this.depthRingBuffer = [];
        this.depthRingBuffer = synthetic.concat(this.depthRingBuffer).slice(-500);
    }

    _getHeatmapColor(norm, palette, opacity, side) {
        const a = Math.max(0.04, Math.min(1.0, norm)) * opacity;
        // DeepCharts Thermal Spectrum (Gold, Orange-Red, Incandescent White)
        if (palette === 'deepcharts_thermal' || palette === 'thermal') {
            if (norm < 0.16) return 'rgba(0, 0, 0, 0)'; // Pitch black / transparent void
            if (norm < 0.38) return `rgba(6, 182, 212, ${a * 0.35})`; // Faint dark cyan
            if (norm < 0.62) return `rgba(14, 165, 233, ${a * 0.65})`; // Electric azure
            if (norm < 0.80) return `rgba(245, 158, 11, ${a * 0.90})`; // Rich golden amber
            if (norm < 0.93) return `rgba(239, 68, 68, ${a * 0.95})`; // Fiery red / vermilion
            return `rgba(255, 255, 255, ${Math.min(1.0, a * 1.35)})`; // White-hot incandescent limit wall!
        }
        if (palette === 'inferno') {
            if (norm < 0.18) return 'rgba(0, 0, 0, 0)';
            if (norm < 0.45) return `rgba(74, 4, 78, ${a * 0.75})`;
            if (norm < 0.70) return `rgba(185, 28, 28, ${a * 0.90})`;
            if (norm < 0.88) return `rgba(234, 88, 12, ${a})`;
            return `rgba(254, 240, 138, ${Math.min(1.0, a * 1.25)})`;
        }
        if (palette === 'cyberpunk') {
            if (norm < 0.18) return 'rgba(0, 0, 0, 0)';
            if (norm < 0.50) return `rgba(30, 27, 75, ${a * 0.75})`;
            if (norm < 0.75) return `rgba(147, 51, 234, ${a * 0.90})`;
            return `rgba(6, 182, 212, ${Math.min(1.0, a * 1.20)})`;
        }
        // Default: obsidian_gold (Institutional Obsidian & Gold)
        if (norm < 0.18) return 'rgba(0, 0, 0, 0)';
        if (norm < 0.45) return `rgba(71, 85, 105, ${a * 0.60})`;
        if (norm < 0.75) return `rgba(217, 119, 6, ${a * 0.85})`;
        return `rgba(250, 204, 21, ${Math.min(1.0, a * 1.25)})`;
    }

    drawLiquidityHeatmap() {
        if (!this.bars || this.bars.length === 0) return;
        const ctx = this.ctx;
        ctx.save();
        try {
            const [minIdx, maxIdx] = this._getVisibleBarRange();
            if (minIdx > maxIdx) return;

            const plotH = this.getEffectiveMainPlotHeight();
            const opacity = this.heatmapOpacity || 0.65;
            const palette = this.heatmapPalette || 'deepcharts_thermal';

            // Clip to plot area so heatmap never bleeds into axis scales or footer matrix
            ctx.beginPath();
            ctx.rect(0, 0, this.plotWidth, plotH);
            ctx.clip();

            const rungStep = this._getFootprintRungStep();
            const cellH = Math.max(3.0, Math.min(22.0, Math.abs(this.priceToY(this.viewport.centerPrice + rungStep) - this.priceToY(this.viewport.centerPrice))));

            // 1. Live Resting Order Book Ladder at Live Price Edge (Sierra Chart / Bookmap Live DOM Standard)
            if (this.latestL2Depth) {
                const bids = this.latestL2Depth.bids || [];
                const asks = this.latestL2Depth.asks || [];
                let maxDepthVol = 10;
                bids.slice(0, 25).forEach(b => { if (b[1] > maxDepthVol) maxDepthVol = b[1]; });
                asks.slice(0, 25).forEach(a => { if (a[1] > maxDepthVol) maxDepthVol = a[1]; });
                const logMaxDepth = Math.log(1 + maxDepthVol) || 1;

                const curBarIdx = this.replayIndex !== null ? Math.min(this.replayIndex, this.bars.length - 1) : this.bars.length - 1;
                const liveX = this.barToX(curBarIdx);
                const ladderW = Math.max(45, Math.min(95, this.plotWidth - liveX));

                const drawRestingRow = (price, size, side) => {
                    if (!isFinite(price) || !isFinite(size) || size <= 0) return;
                    const y = this.priceToY(price);
                    if (isNaN(y) || y < 4 || y > plotH - 4) return;
                    const norm = Math.min(1.0, Math.log(1 + size) / logMaxDepth);
                    const barW = Math.max(6, norm * ladderW);

                    // Green for resting bids, Crimson Rose for resting asks
                    ctx.fillStyle = side === 'bid'
                        ? `rgba(16, 185, 129, ${0.28 + norm * 0.45})`
                        : `rgba(244, 63, 94, ${0.28 + norm * 0.45})`;
                    ctx.fillRect(this.plotWidth - barW, y - cellH / 2, barW, cellH);

                    // Resting volume text badge
                    if (cellH >= 10) {
                        ctx.font = '600 8.5px "JetBrains Mono", monospace';
                        ctx.textAlign = 'right';
                        ctx.textBaseline = 'middle';
                        ctx.fillStyle = '#ffffff';
                        const fmtS = size >= 1000 ? (size / 1000).toFixed(1) + 'K' : String(Math.round(size));
                        ctx.fillText(fmtS, this.plotWidth - 4, y);
                    }
                };

                bids.slice(0, 25).forEach(b => drawRestingRow(Number(b[0]), Number(b[1]), 'bid'));
                asks.slice(0, 25).forEach(a => drawRestingRow(Number(a[0]), Number(a[1]), 'ask'));
            }

            // 2. Trailing Historical Heatmap (Continuous time-aligned resting depth ribbon)
            if (this.depthRingBuffer && this.depthRingBuffer.length > 1) {
                let maxRestingSize = 10;
                this.depthRingBuffer.forEach(snap => {
                    if (snap.bids) snap.bids.forEach(b => { if (b[1] > maxRestingSize) maxRestingSize = b[1]; });
                    if (snap.asks) snap.asks.forEach(a => { if (a[1] > maxRestingSize) maxRestingSize = a[1]; });
                });
                const logMax = Math.log(1 + maxRestingSize) || 1;

                const tfMs = this.getTimeframeMs(this.timeframe) || 60000;
                // colW: one depth snapshot occupies ~2000ms recording interval.
                // Scale to how many pixels that interval covers in the current zoom.
                // e.g. 1m chart (60000ms), pixelsPerBar=54 → colW = (2000/60000)*54 ≈ 1.8 → max(2, …) = 2px
                const depthIntervalMs = 2000; // approximate recording cadence
                const colW = Math.max(2, Math.floor((depthIntervalMs / tfMs) * this.viewport.pixelsPerBar));

                let lastRenderedPixelX = -99999;
                for (let s = 0; s < this.depthRingBuffer.length; s++) {
                    const snap = this.depthRingBuffer[s];
                    if (!snap || !snap.timestamp) continue;
                    const rawX = this.timeToX(snap.timestamp);
                    // Strict guard: only render within the chart plot area (not on price axis)
                    if (isNaN(rawX) || rawX < 0 || rawX > this.plotWidth - 1) continue;

                    // Deduplicate by pixel column to prevent alpha compounding and laser pillar
                    const pixelX = Math.round(rawX);
                    if (Math.abs(pixelX - lastRenderedPixelX) < Math.max(1, Math.round(colW * 0.75))) {
                        continue;
                    }
                    lastRenderedPixelX = pixelX;

                    if (snap.bids) {
                        snap.bids.slice(0, 20).forEach(b => {
                            const y = this.priceToY(Number(b[0]));
                            if (isNaN(y) || y < 0 || y > plotH) return;
                            const norm = Math.min(1.0, Math.log(1 + Number(b[1])) / logMax);
                            const col = this._getHeatmapColor(norm, palette, opacity * 0.70, 'bid');
                            ctx.fillStyle = col;
                            ctx.fillRect(pixelX - colW / 2, y - cellH / 2, colW, cellH);
                        });
                    }
                    if (snap.asks) {
                        snap.asks.slice(0, 20).forEach(a => {
                            const y = this.priceToY(Number(a[0]));
                            if (isNaN(y) || y < 0 || y > plotH) return;
                            const norm = Math.min(1.0, Math.log(1 + Number(a[1])) / logMax);
                            const col = this._getHeatmapColor(norm, palette, opacity * 0.70, 'ask');
                            ctx.fillStyle = col;
                            ctx.fillRect(pixelX - colW / 2, y - cellH / 2, colW, cellH);
                        });
                    }
                }
            }
        } catch (err) {
            console.error('Error drawing liquidity heatmap:', err);
        } finally {
            ctx.restore();
        }
    }

    // --- REAL-TIME TRADE VOLUME BUBBLES ---
    setVolumeBubblesEnabled(enabled) {
        this.showVolumeBubbles = !!enabled;
        if (typeof localStorage !== 'undefined') {
            try { localStorage.setItem('trustledger_bubbles_enabled', this.showVolumeBubbles ? 'true' : 'false'); } catch (e) {}
        }
        this.requestRedraw();
    }

    setVolumeBubblesMinVol(vol) {
        const v = parseFloat(vol);
        if (!isNaN(v) && v >= 1) {
            this.bubbleMinVol = v;
            if (typeof localStorage !== 'undefined') {
                try { localStorage.setItem('trustledger_bubbles_minvol', String(v)); } catch (e) {}
            }
            this.requestRedraw();
        }
    }

    setVolumeBubblesColorMode(mode) {
        if (mode === 'side' || mode === 'delta') {
            this.bubbleColorMode = mode;
            if (typeof localStorage !== 'undefined') {
                try { localStorage.setItem('trustledger_bubbles_colormode', mode); } catch (e) {}
            }
            this.requestRedraw();
        }
    }

    drawVolumeBubbles() {
        if (!this.bars || this.bars.length === 0) return;
        const [minIdx, maxIdx] = this._getVisibleBarRange();
        if (minIdx > maxIdx) return;

        const ctx = this.ctx;
        ctx.save();
        try {
            const plotH = this.getEffectiveMainPlotHeight();
            const colorMode = this.bubbleColorMode || 'side';

            // 1. Adaptive Outlier Volume Profiling (DeepCharts standard):
            // Collect volumes across visible bars to isolate the top 15-20% significant trades.
            const visVols = [];
            for (let i = minIdx; i <= maxIdx; i++) {
                const b = this.bars[i];
                if (b && !b.gap && b.volume) visVols.push(Number(b.volume));
            }
            if (visVols.length === 0) return;
            visVols.sort((a, b) => a - b);

            const p82 = visVols[Math.floor(visVols.length * 0.82)] || 50;
            const p98 = visVols[Math.floor(visVols.length * 0.98)] || p82 * 2;
            const maxVol = visVols[visVols.length - 1] || p82 * 2;

            // Cutoff: Only bars in the top 18% volume AND exceeding user min threshold get a bubble.
            // This stops ordinary bars from drawing bubbles and crowding out the chart!
            const cutoff = Math.max(this.bubbleMinVol || 50, p82);

            ctx.beginPath();
            ctx.rect(0, 0, this.plotWidth, plotH);
            ctx.clip();

            for (let i = minIdx; i <= maxIdx; i++) {
                const bar = this.bars[i];
                if (!bar || bar.gap) continue;
                const vol = Number(bar.volume) || 0;
                if (vol < cutoff) continue; // Skip ordinary candles — only mark major aggression!

                const open = Number(bar.open), close = Number(bar.close), high = Number(bar.high), low = Number(bar.low);
                const x = this.barToX(i);

                // Anchor to Point of Control (POC) or candle body
                const poc = bar.pocPrice || (close >= open ? high - (high - low) * 0.35 : low + (high - low) * 0.35);
                const y = this.priceToY(poc);
                if (y < -20 || y > plotH + 20) continue;

                // Proportional elegant radius (4.5px to 15.0px max — avoids massive 28px balloon overlaps)
                const norm = Math.min(1.0, Math.max(0, (vol - cutoff) / Math.max(1, maxVol - cutoff)));
                const r = 4.5 + norm * 10.5;

                let isBuy = close >= open;
                if (colorMode === 'delta') {
                    const delta = (bar.delta != null) ? bar.delta : (isBuy ? vol * 0.4 : -vol * 0.4);
                    isBuy = delta >= 0;
                }

                // DeepCharts colorway: Emerald (#10b981) for Buy, Magenta/Purple (#c084fc / #ec4899) for Sell
                const fillCol = isBuy ? 'rgba(16, 185, 129, 0.35)' : 'rgba(192, 132, 252, 0.35)';
                const strokeCol = isBuy ? '#10b981' : '#c084fc';

                // Outer bubble body
                ctx.beginPath();
                ctx.arc(x, y, r, 0, Math.PI * 2);
                ctx.fillStyle = fillCol;
                ctx.fill();
                ctx.lineWidth = 1.3;
                ctx.strokeStyle = strokeCol;
                ctx.stroke();

                // Center execution core dot
                ctx.beginPath();
                ctx.arc(x, y, 1.8, 0, Math.PI * 2);
                ctx.fillStyle = '#ffffff';
                ctx.fill();

                // Numeric volume readout only for large clusters
                if (r >= 10) {
                    ctx.font = '700 8px "JetBrains Mono", monospace';
                    ctx.textAlign = 'center';
                    ctx.textBaseline = 'middle';
                    const s = vol >= 1000 ? (vol / 1000).toFixed(1) + 'K' : String(Math.round(vol));

                    // Subtle dark outline for high contrast
                    ctx.fillStyle = '#0f172a';
                    ctx.fillText(s, x + 0.5, y + 0.5);
                    ctx.fillStyle = '#ffffff';
                    ctx.fillText(s, x, y);
                }
            }
        } finally {
            ctx.restore();
        }
    }

    // --- TRAPPED TRADER ABSORPTION DIVERGENCE MARKERS ---
    drawAbsorptionMarkers() {
        if (!this.bars || this.bars.length === 0) return;
        const [minIdx, maxIdx] = this._getVisibleBarRange();
        if (minIdx > maxIdx) return;

        const cvd = this.indicators ? this.indicators.indicators.find(i => i.type === 'cvd') : null;
        if (!cvd || !cvd.divergences || cvd.divergences.length === 0) return;

        const ctx = this.ctx;
        ctx.save();
        try {
            const plotH = this.getEffectiveMainPlotHeight();

            ctx.beginPath();
            ctx.rect(0, 0, this.plotWidth, plotH);
            ctx.clip();

            cvd.divergences.forEach(dv => {
                if (dv.barIndex < minIdx || dv.barIndex > maxIdx) return;
                const bar = this.bars[dv.barIndex];
                if (!bar) return;

                const x = this.barToX(dv.barIndex);
                if (dv.type === 'trap_sellers') {
                    // Bear Trap (Aggressive sellers absorbed at support)
                    const y = this.priceToY(bar.low) + 16;
                    if (y > plotH - 8) return;

                    ctx.fillStyle = 'rgba(6, 78, 59, 0.85)';
                    ctx.strokeStyle = '#10b981';
                    ctx.lineWidth = 1.0;
                    ctx.beginPath();
                    if (typeof ctx.roundRect === 'function') {
                        ctx.roundRect(x - 38, y - 8, 76, 16, 3);
                    } else {
                        ctx.rect(x - 38, y - 8, 76, 16);
                    }
                    ctx.fill();
                    ctx.stroke();

                    ctx.fillStyle = '#6ee7b7';
                    ctx.font = '800 8.5px "JetBrains Mono", monospace';
                    ctx.textAlign = 'center';
                    ctx.textBaseline = 'middle';
                    ctx.fillText('▲ TRAP SELL', x, y);
                } else if (dv.type === 'trap_buyers') {
                    // Bull Trap (Aggressive buyers absorbed at resistance)
                    const y = this.priceToY(bar.high) - 16;
                    if (y < 12) return;

                    ctx.fillStyle = 'rgba(136, 19, 55, 0.85)';
                    ctx.strokeStyle = '#f43f5e';
                    ctx.lineWidth = 1.0;
                    ctx.beginPath();
                    if (typeof ctx.roundRect === 'function') {
                        ctx.roundRect(x - 38, y - 8, 76, 16, 3);
                    } else {
                        ctx.rect(x - 38, y - 8, 76, 16);
                    }
                    ctx.fill();
                    ctx.stroke();

                    ctx.fillStyle = '#fda4af';
                    ctx.font = '800 8.5px "JetBrains Mono", monospace';
                    ctx.textAlign = 'center';
                    ctx.textBaseline = 'middle';
                    ctx.fillText('▼ TRAP BUY', x, y);
                }
            });
        } finally {
            ctx.restore();
        }
    }

    // --- VISIBLE RANGE VOLUME PROFILE (VRVP) ---
    setVRVPEnabled(enabled) {
        this.showVRVP = !!enabled;
        if (typeof localStorage !== 'undefined') {
            try { localStorage.setItem('trustledger_vrvp_enabled', this.showVRVP ? 'true' : 'false'); } catch (e) {}
        }
        this.requestRedraw();
    }

    drawVRVP() {
        if (!this.bars || this.bars.length === 0) return;
        const [minIdx, maxIdx] = this._getVisibleBarRange();
        if (minIdx > maxIdx) return;

        const ctx = this.ctx;
        ctx.save();
        try {
            const plotH = this.getEffectiveMainPlotHeight();
            const vrvpWidth = this.vrvpWidth || 115;
            const rightEdge = this.plotWidth;

        // Collect visible range high/low
        let vHigh = -Infinity;
        let vLow = Infinity;
        for (let i = minIdx; i <= maxIdx; i++) {
            const b = this.bars[i];
            if (b && !b.gap) {
                if (b.high > vHigh) vHigh = b.high;
                if (b.low < vLow) vLow = b.low;
            }
        }
        if (vHigh <= vLow || vHigh === -Infinity) return;

        const rungStep = this._getFootprintRungStep(vLow, vHigh);
        const buckets = new Map(); // priceKey -> { buyVol, sellVol, totalVol }
        let totalVisibleVol = 0;

        for (let i = minIdx; i <= maxIdx; i++) {
            const bar = this.bars[i];
            if (!bar || bar.gap) continue;
            this._ensureBarMicrostructure(bar);

            const ms = bar.microstructure;
            if (ms && ms.rungs && ms.rungs.length > 0) {
                ms.rungs.forEach(r => {
                    const k = Math.round(r.price / rungStep) * rungStep;
                    const prev = buckets.get(k) || { buyVol: 0, sellVol: 0, totalVol: 0 };
                    prev.buyVol += (r.askVol || 0);
                    prev.sellVol += (r.bidVol || 0);
                    prev.totalVol += (r.totalVol || 0);
                    totalVisibleVol += (r.totalVol || 0);
                    buckets.set(k, prev);
                });
            } else {
                const k = Math.round(bar.close / rungStep) * rungStep;
                const v = bar.volume || 10;
                const prev = buckets.get(k) || { buyVol: 0, sellVol: 0, totalVol: 0 };
                const isBuy = bar.close >= bar.open;
                prev.buyVol += isBuy ? v * 0.6 : v * 0.4;
                prev.sellVol += isBuy ? v * 0.4 : v * 0.6;
                prev.totalVol += v;
                totalVisibleVol += v;
                buckets.set(k, prev);
            }
        }

        if (buckets.size === 0) return;

        // Locate VPOC and find max bucket volume for scaling
        let vpocPrice = 0;
        let maxBucketVol = 0;
        const sortedPrices = Array.from(buckets.keys()).sort((a, b) => a - b);

        sortedPrices.forEach(p => {
            const b = buckets.get(p);
            if (b.totalVol > maxBucketVol) {
                maxBucketVol = b.totalVol;
                vpocPrice = p;
            }
        });

        // Calculate 70% Value Area
        const targetVA = totalVisibleVol * 0.70;
        let vaVol = buckets.get(vpocPrice)?.totalVol || 0;
        let upIdx = sortedPrices.indexOf(vpocPrice);
        let downIdx = upIdx;
        let vahPrice = vpocPrice;
        let valPrice = vpocPrice;

        while (vaVol < targetVA && (upIdx < sortedPrices.length - 1 || downIdx > 0)) {
            const nextUpVol = (upIdx < sortedPrices.length - 1) ? (buckets.get(sortedPrices[upIdx + 1])?.totalVol || 0) : 0;
            const nextDownVol = (downIdx > 0) ? (buckets.get(sortedPrices[downIdx - 1])?.totalVol || 0) : 0;

            if (nextUpVol >= nextDownVol && upIdx < sortedPrices.length - 1) {
                upIdx++;
                vaVol += nextUpVol;
                vahPrice = sortedPrices[upIdx];
            } else if (downIdx > 0) {
                downIdx--;
                vaVol += nextDownVol;
                valPrice = sortedPrices[downIdx];
            } else if (upIdx < sortedPrices.length - 1) {
                upIdx++;
                vaVol += nextUpVol;
                vahPrice = sortedPrices[upIdx];
            } else {
                break;
            }
        }

        ctx.beginPath();
        ctx.rect(0, 0, this.plotWidth, plotH);
        ctx.clip();

        const cellH = Math.max(2.0, Math.abs(this.priceToY(vLow + rungStep) - this.priceToY(vLow)));

        // 1. Render Histogram Bins
        sortedPrices.forEach(price => {
            const b = buckets.get(price);
            const y = this.priceToY(price);
            if (y < -5 || y > plotH + 5) return;

            const isValueArea = price >= valPrice && price <= vahPrice;
            const isPOC = Math.abs(price - vpocPrice) < rungStep * 0.5;

            const totalW = (b.totalVol / maxBucketVol) * vrvpWidth;
            const buyRatio = b.totalVol > 0 ? (b.buyVol / b.totalVol) : 0.5;
            const buyW = totalW * buyRatio;
            const sellW = totalW - buyW;

            // Buy volume bar
            ctx.fillStyle = isPOC
                ? 'rgba(251, 191, 36, 0.75)'
                : (isValueArea ? 'rgba(56, 189, 248, 0.45)' : 'rgba(100, 116, 139, 0.22)');
            ctx.fillRect(rightEdge - totalW, y - cellH / 2, buyW, cellH - 0.5);

            // Sell volume bar
            ctx.fillStyle = isPOC
                ? 'rgba(251, 191, 36, 0.75)'
                : (isValueArea ? 'rgba(244, 63, 94, 0.45)' : 'rgba(148, 163, 184, 0.22)');
            ctx.fillRect(rightEdge - totalW + buyW, y - cellH / 2, sellW, cellH - 0.5);
        });

        // 2. Project VPOC Ray across full chart
        const yPOC = this.priceToY(vpocPrice);
        if (yPOC >= 0 && yPOC <= plotH) {
            ctx.save();
            ctx.strokeStyle = '#fbbf24';
            ctx.lineWidth = 1.6;
            ctx.beginPath();
            ctx.moveTo(0, yPOC);
            ctx.lineTo(this.plotWidth, yPOC);
            ctx.stroke();

            // Golden VPOC label
            ctx.fillStyle = '#fbbf24';
            ctx.fillRect(this.plotWidth - 72, yPOC - 8, 70, 16);
            ctx.fillStyle = '#0f172a';
            ctx.font = '800 9px "JetBrains Mono", monospace';
            ctx.textAlign = 'center';
            ctx.textBaseline = 'middle';
            ctx.fillText(`VPOC ${this.formatPrice(vpocPrice)}`, this.plotWidth - 37, yPOC);
            ctx.restore();
        }

        // 3. Project VAH and VAL lines
        const yVAH = this.priceToY(vahPrice);
        const yVAL = this.priceToY(valPrice);

        ctx.save();
        ctx.strokeStyle = 'rgba(56, 189, 248, 0.75)';
        ctx.lineWidth = 1.2;
        ctx.setLineDash([4, 4]);

        if (yVAH >= 0 && yVAH <= plotH) {
            ctx.beginPath(); ctx.moveTo(0, yVAH); ctx.lineTo(this.plotWidth, yVAH); ctx.stroke();
            ctx.fillStyle = '#38bdf8';
            ctx.font = '600 8.5px "JetBrains Mono", monospace';
            ctx.textAlign = 'right';
            ctx.fillText(`VAH 70% ${this.formatPrice(vahPrice)}`, this.plotWidth - vrvpWidth - 6, yVAH - 3);
        }

        if (yVAL >= 0 && yVAL <= plotH) {
            ctx.beginPath(); ctx.moveTo(0, yVAL); ctx.lineTo(this.plotWidth, yVAL); ctx.stroke();
            ctx.fillStyle = '#38bdf8';
            ctx.font = '600 8.5px "JetBrains Mono", monospace';
            ctx.textAlign = 'right';
            ctx.fillText(`VAL 70% ${this.formatPrice(valPrice)}`, this.plotWidth - vrvpWidth - 6, yVAL + 10);
        }
        ctx.restore();
    } catch (err) {
        console.error('Error drawing VRVP profile:', err);
    } finally {
        try { ctx.restore(); } catch (_) {}
    }
}

    // --- OPTIONS GAMMA EXPOSURE (GEX) & ZERO GAMMA FLIP RAY ---
    setGEXEnabled(enabled) {
        this.showGEX = !!enabled;
        if (typeof localStorage !== 'undefined') {
            try { localStorage.setItem('trustledger_gex_enabled', this.showGEX ? 'true' : 'false'); } catch (e) {}
        }
        if (this.showGEX) {
            this.fetchGEXData();
        }
        this.requestRedraw();
    }

    fetchGEXData() {
        if (!this.showGEX) return;
        const now = Date.now();
        if (this._gexLastFetch && (now - this._gexLastFetch < 10000)) return; // 10s throttle
        if (this._gexFetching) return;
        this._gexFetching = true;
        this._gexLastFetch = now;

        const symbol = this.symbol || 'BTCUSDT';
        const curBar = (this.bars && this.bars.length > 0) ? this.bars[this.bars.length - 1] : null;
        const curPrice = curBar ? Number(curBar.close) : 0;
        const spotQuery = curPrice > 0 ? `&spot=${curPrice}` : '';
        const host = window.location.hostname || 'localhost';
        const apiUrl = `http://${host}:8000/api/v1/market/gex/${symbol}?provider=auto${spotQuery}`;

        fetch(apiUrl)
            .then(res => res.json())
            .then(json => {
                this._gexFetching = false;
                if (json && json.status === 'success' && json.data) {
                    this.realGexData = json.data;
                    this.gexFlipPrice = json.data.flipPrice;
                    this.gexRegime = json.data.regime;
                    this.gexData = json.data;
                    this.requestRedraw();
                }
            })
            .catch(err => {
                this._gexFetching = false;
                console.warn('GEX fetch failed:', err);
            });
    }

    _ensureGEXData() {
        if (!this.bars || this.bars.length === 0) return null;
        if (this.realGexData && this.realGexData.strikes && this.realGexData.strikes.length > 0) {
            this.gexFlipPrice = this.realGexData.flipPrice;
            this.gexRegime = this.realGexData.regime;
            this.gexData = this.realGexData;
            return this.gexData;
        }
        if (!this.allowSyntheticFallback) {
            this.gexFlipPrice = null;
            this.gexData = null;
            return null;
        }
        const curBar = (this.replayIndex !== null && this.bars[this.replayIndex]) ? this.bars[this.replayIndex] : this.bars[this.bars.length - 1];
        if (!curBar) return null;

        const currentPrice = Number(curBar.close);
        const step = this._getFootprintRungStep(curBar.low, curBar.high) * 8.0;

        // Generate / compute dealer strike gamma ladder around current spot price
        const strikes = [];
        let netGammaSum = 0;
        let zeroFlipCandidate = null;
        let prevNetGex = null;

        for (let s = -12; s <= 12; s++) {
            const strike = currentPrice + (s * step);
            const dist = (strike - currentPrice) / (step * 4.0);

            // Black-Scholes Gamma Kernel: Γ ~ exp(-d1^2 / 2)
            const gammaKernel = Math.exp(-0.5 * dist * dist);
            // Call GEX dominates above spot, Put GEX dominates below spot (dealer inventory skew)
            const callOI = 1500 * (1.0 + Math.sin(strike * 1000) * 0.3) * (s >= -2 ? 1.5 : 0.6);
            const putOI = 1600 * (1.0 + Math.cos(strike * 1000) * 0.3) * (s <= 2 ? 1.6 : 0.5);

            const callGex = callOI * gammaKernel * 0.1;
            const putGex = putOI * gammaKernel * 0.1;
            const netGex = callGex - putGex;
            netGammaSum += netGex;

            if (prevNetGex !== null && ((prevNetGex < 0 && netGex >= 0) || (prevNetGex >= 0 && netGex < 0))) {
                zeroFlipCandidate = strike;
            }
            prevNetGex = netGex;

            strikes.push({ strike, callGex, putGex, netGex });
        }

        // If no crossing found in range, set flip price slightly below or above spot
        const flipPrice = zeroFlipCandidate || (currentPrice - (step * 1.5));
        const regime = currentPrice >= flipPrice ? 'POSITIVE' : 'NEGATIVE';

        this.gexFlipPrice = flipPrice;
        this.gexRegime = regime;
        this.gexData = { currentPrice, flipPrice, regime, netGammaSum, strikes };
        return this.gexData;
    }

    drawGEXProfile() {
        try {
            const data = this._ensureGEXData();
            if (!data) return;

            const ctx = this.ctx;
            const plotH = this.getEffectiveMainPlotHeight();
            const flipY = (data.flipPrice != null && isFinite(data.flipPrice)) ? this.priceToY(data.flipPrice) : null;

            ctx.save();
            ctx.beginPath();
            ctx.rect(0, 0, this.plotWidth, plotH);
            ctx.clip();

            // 1. Strike Gamma Histogram on Right Chart Margin
            if (Array.isArray(data.strikes) && data.strikes.length > 0) {
                let maxGex = 1;
                data.strikes.forEach(s => {
                    const m = Math.max(Number(s.callGex) || 0, Number(s.putGex) || 0);
                    if (m > maxGex) maxGex = m;
                });

                const barMaxW = 60;
                const rightEdge = this.plotWidth;

                data.strikes.forEach(s => {
                    if (s.strike == null || !isFinite(s.strike)) return;
                    const y = this.priceToY(s.strike);
                    if (y < 4 || y > plotH - 4) return;

                    const callW = maxGex > 0 ? ((Number(s.callGex) || 0) / maxGex) * barMaxW : 0;
                    const putW = maxGex > 0 ? ((Number(s.putGex) || 0) / maxGex) * barMaxW : 0;

                    // Green Call Gamma
                    if (callW > 0) {
                        ctx.fillStyle = 'rgba(16, 185, 129, 0.45)';
                        ctx.fillRect(rightEdge - callW, y - 2.5, callW, 2.5);
                    }

                    // Red Put Gamma
                    if (putW > 0) {
                        ctx.fillStyle = 'rgba(244, 63, 94, 0.45)';
                        ctx.fillRect(rightEdge - putW, y, putW, 2.5);
                    }
                });
            }

            // 2. Project Call Wall Ray (Major Resistance)
            if (data.callWall != null && isFinite(data.callWall)) {
                const callY = this.priceToY(data.callWall);
                if (callY >= 0 && callY <= plotH) {
                    ctx.save();
                    ctx.strokeStyle = '#10b981';
                    ctx.lineWidth = 1.4;
                    ctx.setLineDash([4, 4]);
                    ctx.beginPath();
                    ctx.moveTo(0, callY);
                    ctx.lineTo(this.plotWidth, callY);
                    ctx.stroke();

                    ctx.fillStyle = '#10b981';
                    ctx.fillRect(10, callY - 9, 130, 18);
                    ctx.fillStyle = '#0f172a';
                    ctx.font = '800 8.5px "JetBrains Mono", monospace';
                    ctx.textAlign = 'center';
                    ctx.textBaseline = 'middle';
                    ctx.fillText(`🟢 CALL WALL: ${this.formatPrice(data.callWall)}`, 75, callY);
                    ctx.restore();
                }
            }

            // 3. Project Put Wall Ray (Major Support)
            if (data.putWall != null && isFinite(data.putWall)) {
                const putY = this.priceToY(data.putWall);
                if (putY >= 0 && putY <= plotH) {
                    ctx.save();
                    ctx.strokeStyle = '#f43f5e';
                    ctx.lineWidth = 1.4;
                    ctx.setLineDash([4, 4]);
                    ctx.beginPath();
                    ctx.moveTo(0, putY);
                    ctx.lineTo(this.plotWidth, putY);
                    ctx.stroke();

                    ctx.fillStyle = '#f43f5e';
                    ctx.fillRect(10, putY - 9, 130, 18);
                    ctx.fillStyle = '#ffffff';
                    ctx.font = '800 8.5px "JetBrains Mono", monospace';
                    ctx.textAlign = 'center';
                    ctx.textBaseline = 'middle';
                    ctx.fillText(`🔴 PUT WALL: ${this.formatPrice(data.putWall)}`, 75, putY);
                    ctx.restore();
                }
            }

            // 4. Project Zero Gamma Flip Ray
            if (flipY != null && flipY >= 0 && flipY <= plotH) {
                ctx.save();
                ctx.strokeStyle = '#f59e0b';
                ctx.lineWidth = 1.6;
                ctx.setLineDash([5, 4]);
                ctx.beginPath();
                ctx.moveTo(0, flipY);
                ctx.lineTo(this.plotWidth, flipY);
                ctx.stroke();

                // Zero Gamma Flip Badge Pill
                ctx.fillStyle = '#f59e0b';
                ctx.fillRect(10, flipY - 9, 130, 18);
                ctx.fillStyle = '#0f172a';
                ctx.font = '800 8.5px "JetBrains Mono", monospace';
                ctx.textAlign = 'center';
                ctx.textBaseline = 'middle';
                ctx.fillText(`⚡ ZERO GAMMA: ${this.formatPrice(data.flipPrice)}`, 75, flipY);
                ctx.restore();
            }

            // 5. Top-Right Floating Regime Cockpit Pill
            const isNeg = data.regime === 'NEGATIVE';
            const srcTag = (data.source || '').includes('DERIBIT') ? 'DERIBIT OI' : ((data.source || '').includes('CME') ? 'CME OI' : 'SYNTH');
            const badgeText = isNeg
                ? `⚠️ NEGATIVE GAMMA [${srcTag}] — HIGH CASCADE RISK (MM Short Gamma)`
                : `🛡️ POSITIVE GAMMA [${srcTag}] — VOLATILITY PINNING (MM Long Gamma)`;
            const badgeBg = isNeg ? 'rgba(159, 18, 57, 0.90)' : 'rgba(6, 95, 70, 0.90)';
            const badgeBorder = isNeg ? '#f43f5e' : '#10b981';

            ctx.font = '700 9px "JetBrains Mono", monospace';
            const txtW = ctx.measureText(badgeText).width;
            const bX = Math.max(10, this.plotWidth - txtW - 24);
            const bY = 12;

            ctx.fillStyle = badgeBg;
            ctx.strokeStyle = badgeBorder;
            ctx.lineWidth = 1.2;
            ctx.beginPath();
            if (typeof ctx.roundRect === 'function') {
                ctx.roundRect(bX, bY, txtW + 16, 20, 4);
            } else {
                ctx.rect(bX, bY, txtW + 16, 20);
            }
            ctx.fill();
            ctx.stroke();

            ctx.fillStyle = '#ffffff';
            ctx.textAlign = 'left';
            ctx.textBaseline = 'middle';
            ctx.fillText(badgeText, bX + 8, bY + 10);
        } catch (err) {
            console.error('Error drawing GEX profile:', err);
        } finally {
            try { this.ctx.restore(); } catch (e) {}
        }
    }

    drawBarChart() {
        if (!this.bars || this.bars.length === 0) return;
        const [minIdx, maxIdx] = this._getVisibleBarRange();
        if (minIdx > maxIdx) return;

        for (let i = minIdx; i <= maxIdx; i++) {
            const bar = this.bars[i];
            if (!bar || bar.gap) continue;
            const open = Number(bar.open), high = Number(bar.high), low = Number(bar.low), close = Number(bar.close);
            if (isNaN(open) || isNaN(high) || isNaN(low) || isNaN(close)) continue;

            const x = this.barToX(i);
            const w = Math.max(2, this.viewport.pixelsPerBar - 2);
            const yOpen = this.priceToY(open), yClose = this.priceToY(close);
            const yHigh = this.priceToY(high), yLow = this.priceToY(low);
            const color = close >= open ? '#089981' : '#f23645';

            this.ctx.strokeStyle = color;
            this.ctx.lineWidth = 1.4;
            this.ctx.beginPath();
            this.ctx.moveTo(x, yHigh);
            this.ctx.lineTo(x, yLow);
            this.ctx.moveTo(x - w / 2, yOpen);
            this.ctx.lineTo(x, yOpen);
            this.ctx.moveTo(x, yClose);
            this.ctx.lineTo(x + w / 2, yClose);
            this.ctx.stroke();
        }
    }

    drawHollowCandles() {
        if (!this.bars || this.bars.length === 0) return;
        const [minIdx, maxIdx] = this._getVisibleBarRange();
        if (minIdx > maxIdx) return;

        for (let i = minIdx; i <= maxIdx; i++) {
            const bar = this.bars[i];
            if (!bar || bar.gap) continue;
            const open = Number(bar.open), high = Number(bar.high), low = Number(bar.low), close = Number(bar.close);
            if (isNaN(open) || isNaN(high) || isNaN(low) || isNaN(close)) continue;

            const x = this.barToX(i);
            const w = Math.max(1, this.viewport.pixelsPerBar - 2);
            let yOpen = this.priceToY(open), yClose = this.priceToY(close);
            let yHigh = this.priceToY(high), yLow = this.priceToY(low);

            if (Math.abs(yLow - yHigh) < 4) {
                const centerY = (yHigh + yLow) / 2;
                yHigh = centerY - 2; yLow = centerY + 2;
            }

            const isBullish = close >= open;
            const color = isBullish ? '#089981' : '#f23645';

            this.ctx.strokeStyle = color;
            this.ctx.lineWidth = 1.2;
            this.ctx.beginPath();
            this.ctx.moveTo(x, yHigh);
            this.ctx.lineTo(x, yLow);
            this.ctx.stroke();

            const bodyHeight = Math.max(2, Math.abs(yClose - yOpen));
            const bodyTop = Math.min(yOpen, yClose);

            if (isBullish) {
                this.ctx.strokeStyle = color;
                this.ctx.lineWidth = 1.5;
                this.ctx.strokeRect(x - w / 2, bodyTop, w, bodyHeight);
            } else {
                this.ctx.fillStyle = color;
                this.ctx.fillRect(x - w / 2, bodyTop, w, bodyHeight);
            }
        }
    }

    drawVolumeCandles() {
        if (!this.bars || this.bars.length === 0) return;
        const [minIdx, maxIdx] = this._getVisibleBarRange();
        if (minIdx > maxIdx) return;

        let totalVol = 0, count = 0;
        for (let i = minIdx; i <= maxIdx; i++) {
            if (this.bars[i] && !this.bars[i].gap) {
                totalVol += Number(this.bars[i].volume || 100);
                count++;
            }
        }
        const avgVol = count > 0 ? (totalVol / count) : 100;

        for (let i = minIdx; i <= maxIdx; i++) {
            const bar = this.bars[i];
            if (!bar || bar.gap) continue;
            const open = Number(bar.open), high = Number(bar.high), low = Number(bar.low), close = Number(bar.close);
            if (isNaN(open) || isNaN(high) || isNaN(low) || isNaN(close)) continue;

            const x = this.barToX(i);
            const volRatio = Math.min(2.0, Math.max(0.3, Number(bar.volume || 100) / avgVol));
            const w = Math.max(1, (this.viewport.pixelsPerBar - 2) * volRatio);

            let yOpen = this.priceToY(open), yClose = this.priceToY(close);
            let yHigh = this.priceToY(high), yLow = this.priceToY(low);

            if (Math.abs(yLow - yHigh) < 4) {
                const centerY = (yHigh + yLow) / 2;
                yHigh = centerY - 2; yLow = centerY + 2;
            }

            const isBullish = close >= open;
            const color = isBullish ? '#089981' : '#f23645';

            this.ctx.strokeStyle = color;
            this.ctx.lineWidth = 1.2;
            this.ctx.beginPath();
            this.ctx.moveTo(x, yHigh);
            this.ctx.lineTo(x, yLow);
            this.ctx.stroke();

            const bodyHeight = Math.max(2, Math.abs(yClose - yOpen));
            this.ctx.fillStyle = color;
            this.ctx.fillRect(x - w / 2, Math.min(yOpen, yClose), w, bodyHeight);
        }
    }

    drawLineChart(hasMarkers = false) {
        if (!this.bars || this.bars.length === 0) return;
        const [minIdx, maxIdx] = this._getVisibleBarRange();
        if (minIdx > maxIdx) return;

        this.ctx.strokeStyle = '#3b82f6';
        this.ctx.lineWidth = 2.0;
        this.ctx.beginPath();

        let first = true;
        for (let i = minIdx; i <= maxIdx; i++) {
            const bar = this.bars[i];
            if (!bar || bar.gap) { first = true; continue; }
            const x = this.barToX(i);
            const y = this.priceToY(bar.close);
            if (first) {
                this.ctx.moveTo(x, y);
                first = false;
            } else {
                this.ctx.lineTo(x, y);
            }
        }
        this.ctx.stroke();

        if (hasMarkers) {
            this.ctx.fillStyle = '#38bdf8';
            for (let i = minIdx; i <= maxIdx; i++) {
                const bar = this.bars[i];
                if (!bar || bar.gap) continue;
                const x = this.barToX(i);
                const y = this.priceToY(bar.close);
                this.ctx.beginPath();
                this.ctx.arc(x, y, 3, 0, Math.PI * 2);
                this.ctx.fill();
            }
        }
    }

    drawStepLineChart() {
        if (!this.bars || this.bars.length === 0) return;
        const [minIdx, maxIdx] = this._getVisibleBarRange();
        if (minIdx > maxIdx) return;

        this.ctx.strokeStyle = '#3b82f6';
        this.ctx.lineWidth = 2.0;
        this.ctx.beginPath();

        let prevX = null, prevY = null;
        for (let i = minIdx; i <= maxIdx; i++) {
            const bar = this.bars[i];
            if (!bar || bar.gap) { prevX = null; prevY = null; continue; }
            const x = this.barToX(i);
            const y = this.priceToY(bar.close);
            if (prevX === null) {
                this.ctx.moveTo(x, y);
            } else {
                this.ctx.lineTo(x, prevY);
                this.ctx.lineTo(x, y);
            }
            prevX = x; prevY = y;
        }
        this.ctx.stroke();
    }

    drawAreaChart() {
        if (!this.bars || this.bars.length === 0) return;
        const [minIdx, maxIdx] = this._getVisibleBarRange();
        if (minIdx > maxIdx) return;

        const bottomY = this.mainPlotHeight;

        const grad = this.ctx.createLinearGradient(0, 0, 0, bottomY);
        grad.addColorStop(0, 'rgba(59, 130, 246, 0.28)');
        grad.addColorStop(1, 'rgba(59, 130, 246, 0.00)');

        this.ctx.fillStyle = grad;
        this.ctx.beginPath();

        let firstX = null, lastX = null;
        let first = true;
        for (let i = minIdx; i <= maxIdx; i++) {
            const bar = this.bars[i];
            if (!bar || bar.gap) continue;
            const x = this.barToX(i);
            const y = this.priceToY(bar.close);
            if (first) {
                this.ctx.moveTo(x, bottomY);
                this.ctx.lineTo(x, y);
                firstX = x; first = false;
            } else {
                this.ctx.lineTo(x, y);
            }
            lastX = x;
        }
        if (lastX !== null) {
            this.ctx.lineTo(lastX, bottomY);
            this.ctx.closePath();
            this.ctx.fill();
        }

        this.drawLineChart(false);
    }

    drawHlcAreaChart() {
        if (!this.bars || this.bars.length === 0) return;
        const [minIdx, maxIdx] = this._getVisibleBarRange();
        if (minIdx > maxIdx) return;

        this.ctx.fillStyle = 'rgba(56, 189, 248, 0.15)';
        this.ctx.beginPath();

        let first = true;
        for (let i = minIdx; i <= maxIdx; i++) {
            const bar = this.bars[i];
            if (!bar || bar.gap) continue;
            const x = this.barToX(i);
            const yH = this.priceToY(bar.high);
            if (first) { this.ctx.moveTo(x, yH); first = false; }
            else { this.ctx.lineTo(x, yH); }
        }
        for (let i = maxIdx; i >= minIdx; i--) {
            const bar = this.bars[i];
            if (!bar || bar.gap) continue;
            const x = this.barToX(i);
            const yL = this.priceToY(bar.low);
            this.ctx.lineTo(x, yL);
        }
        this.ctx.closePath();
        this.ctx.fill();

        this.drawLineChart(false);
    }

    drawBaselineChart() {
        if (!this.bars || this.bars.length === 0) return;
        const [minIdx, maxIdx] = this._getVisibleBarRange();
        if (minIdx > maxIdx) return;

        const basePrice = this.viewport.centerPrice || Number(this.bars[0].close);
        const baseY = this.priceToY(basePrice);

        this.ctx.strokeStyle = 'rgba(255, 255, 255, 0.35)';
        this.ctx.setLineDash([4, 4]);
        this.ctx.beginPath();
        this.ctx.moveTo(0, baseY);
        this.ctx.lineTo(this.plotWidth, baseY);
        this.ctx.stroke();
        this.ctx.setLineDash([]);

        for (let i = minIdx; i <= maxIdx; i++) {
            const bar = this.bars[i];
            if (!bar || bar.gap) continue;
            const x = this.barToX(i);
            const yClose = this.priceToY(bar.close);
            const w = Math.max(1, this.viewport.pixelsPerBar - 2);

            const isAbove = bar.close >= basePrice;
            this.ctx.fillStyle = isAbove ? 'rgba(8, 153, 129, 0.35)' : 'rgba(242, 54, 69, 0.35)';
            this.ctx.fillRect(x - w / 2, Math.min(baseY, yClose), w, Math.max(1, Math.abs(yClose - baseY)));

            this.ctx.strokeStyle = isAbove ? '#089981' : '#f23645';
            this.ctx.lineWidth = 1.5;
            this.ctx.beginPath();
            this.ctx.moveTo(x - w / 2, yClose);
            this.ctx.lineTo(x + w / 2, yClose);
            this.ctx.stroke();
        }
    }

    drawColumnsChart() {
        if (!this.bars || this.bars.length === 0) return;
        const [minIdx, maxIdx] = this._getVisibleBarRange();
        if (minIdx > maxIdx) return;

        const bottomY = this.mainPlotHeight;

        for (let i = minIdx; i <= maxIdx; i++) {
            const bar = this.bars[i];
            if (!bar || bar.gap) continue;
            const x = this.barToX(i);
            const yClose = this.priceToY(bar.close);
            const w = Math.max(1, this.viewport.pixelsPerBar - 2);
            const color = bar.close >= bar.open ? '#089981' : '#f23645';

            this.ctx.fillStyle = color;
            this.ctx.fillRect(x - w / 2, yClose, w, Math.max(1, bottomY - yClose));
        }
    }

    drawHighLowChart() {
        if (!this.bars || this.bars.length === 0) return;
        const [minIdx, maxIdx] = this._getVisibleBarRange();
        if (minIdx > maxIdx) return;

        for (let i = minIdx; i <= maxIdx; i++) {
            const bar = this.bars[i];
            if (!bar || bar.gap) continue;
            const x = this.barToX(i);
            const yHigh = this.priceToY(bar.high);
            const yLow = this.priceToY(bar.low);
            const w = Math.max(2, this.viewport.pixelsPerBar - 2);
            const color = bar.close >= bar.open ? '#089981' : '#f23645';

            const height = Math.max(2, yLow - yHigh);
            this.ctx.fillStyle = color;
            this.ctx.fillRect(x - w / 2, yHigh, w, height);
        }
    }

    drawHeikinAshiChart() {
        if (!this.bars || this.bars.length === 0) return;
        const [minIdx, maxIdx] = this._getVisibleBarRange();
        if (minIdx > maxIdx) return;

        let prevHaOpen = Number(this.bars[0].open);
        let prevHaClose = Number(this.bars[0].close);

        for (let i = minIdx; i <= maxIdx; i++) {
            const bar = this.bars[i];
            if (!bar || bar.gap) continue;
            const open = Number(bar.open), high = Number(bar.high), low = Number(bar.low), close = Number(bar.close);

            const haClose = (open + high + low + close) / 4;
            const haOpen = i === 0 ? (open + close) / 2 : (prevHaOpen + prevHaClose) / 2;
            const haHigh = Math.max(high, haOpen, haClose);
            const haLow = Math.min(low, haOpen, haClose);

            prevHaOpen = haOpen;
            prevHaClose = haClose;

            const x = this.barToX(i);
            const w = Math.max(1, this.viewport.pixelsPerBar - 2);
            let yOpen = this.priceToY(haOpen), yClose = this.priceToY(haClose);
            let yHigh = this.priceToY(haHigh), yLow = this.priceToY(haLow);

            if (Math.abs(yLow - yHigh) < 4) {
                const centerY = (yHigh + yLow) / 2;
                yHigh = centerY - 2; yLow = centerY + 2;
            }

            const isBullish = haClose >= haOpen;
            const color = isBullish ? '#089981' : '#f23645';

            this.ctx.strokeStyle = color;
            this.ctx.lineWidth = 1.2;
            this.ctx.beginPath();
            this.ctx.moveTo(x, yHigh);
            this.ctx.lineTo(x, yLow);
            this.ctx.stroke();

            const bodyHeight = Math.max(2, Math.abs(yClose - yOpen));
            this.ctx.fillStyle = color;
            this.ctx.fillRect(x - w / 2, Math.min(yOpen, yClose), w, bodyHeight);
        }
    }

    drawRenkoChart() {
        if (!this.bars || this.bars.length === 0) return;
        const [minIdx, maxIdx] = this._getVisibleBarRange();
        if (minIdx > maxIdx) return;

        const lastPrice = Number(this.bars[this.bars.length - 1].close);
        const brickSize = lastPrice > 1000 ? 5.0 : (lastPrice > 50 ? 0.50 : 0.00050);

        let renkoPrice = Math.floor(Number(this.bars[0].close) / brickSize) * brickSize;

        for (let i = minIdx; i <= maxIdx; i++) {
            const bar = this.bars[i];
            if (!bar || bar.gap) continue;
            const close = Number(bar.close);
            const x = this.barToX(i);
            const w = Math.max(2, this.viewport.pixelsPerBar - 2);

            if (close >= renkoPrice + brickSize) {
                renkoPrice += brickSize;
                const yTop = this.priceToY(renkoPrice);
                const yBot = this.priceToY(renkoPrice - brickSize);
                this.ctx.fillStyle = '#089981';
                this.ctx.fillRect(x - w / 2, yTop, w, Math.max(2, yBot - yTop));
            } else if (close <= renkoPrice - brickSize) {
                renkoPrice -= brickSize;
                const yTop = this.priceToY(renkoPrice + brickSize);
                const yBot = this.priceToY(renkoPrice);
                this.ctx.fillStyle = '#f23645';
                this.ctx.fillRect(x - w / 2, yTop, w, Math.max(2, yBot - yTop));
            } else {
                const yTop = this.priceToY(renkoPrice + brickSize);
                const yBot = this.priceToY(renkoPrice);
                this.ctx.fillStyle = '#089981';
                this.ctx.fillRect(x - w / 2, yTop, w, Math.max(2, yBot - yTop));
            }
        }
    }

    _isGapBar(barOrIndex) {
        const b = typeof barOrIndex === 'number' ? this.bars[barOrIndex] : barOrIndex;
        return !!(b && b.gap);
    }

    drawOverlayIndicators() {
        const overlays = this.indicators.indicators.filter(i => i.style.pane === 'overlay' && i.visible !== false);
        const minIdx = Math.max(0, Math.floor(this.xToBar(0)));
        let maxIdx = Math.min(this.bars.length - 1, Math.ceil(this.xToBar(this.plotWidth)));
        if (this.replayIndex !== null && this.replayIndex !== undefined) {
            maxIdx = Math.min(maxIdx, this.replayIndex);
        }
        if (minIdx > maxIdx) return;

        overlays.forEach(ind => {
            const series = ind.outputs.value;
            if (!series) return;

            this.ctx.strokeStyle = ind.style.color;
            this.ctx.lineWidth = ind.style.width;
            this.ctx.beginPath();
            
            let first = true;
            for (let i = minIdx; i <= maxIdx; i++) {
                const bar = this.bars[i];
                if (bar && bar.gap) {
                    // Break the indicator line across a data gap: end the
                    // current segment so no fake value is connected through.
                    this.ctx.stroke();
                    this.ctx.beginPath();
                    first = true;
                    continue;
                }
                const val = series[i];
                if (val !== null && val !== undefined) {
                    const x = this.barToX(i);
                    const y = this.priceToY(val);
                    if (first) {
                        this.ctx.moveTo(x, y);
                        first = false;
                    } else {
                        this.ctx.lineTo(x, y);
                    }
                }
            }
            this.ctx.stroke();
        });
    }

    drawSubpaneIndicators() {
        const subList = this.subpanes;
        const minIdx = Math.max(0, Math.floor(this.xToBar(0)));
        let maxIdx = Math.min(this.bars.length - 1, Math.ceil(this.xToBar(this.plotWidth)));
        if (this.replayIndex !== null && this.replayIndex !== undefined) {
            maxIdx = Math.min(maxIdx, this.replayIndex);
        }
        if (minIdx > maxIdx) return;

        let currentYStart = this.mainPlotHeight;

        subList.forEach(ind => {
            // Draw border divider
            this.ctx.strokeStyle = '#1e293b';
            this.ctx.lineWidth = 1.0;
            this.ctx.beginPath();
            this.ctx.moveTo(0, currentYStart);
            this.ctx.lineTo(this.viewport.chartWidth, currentYStart);
            this.ctx.stroke();

            // Clear subpane background
            this.ctx.fillStyle = '#090b11';
            this.ctx.fillRect(0, currentYStart + 1, this.plotWidth, this.subpaneHeight - 1);

            // Subpane right axis clear background
            this.ctx.fillStyle = '#0c0e14';
            this.ctx.fillRect(this.plotWidth + 1, currentYStart + 1, this.viewport.rightAxisWidth - 1, this.subpaneHeight - 1);

            const series = ind.outputs.value || ind.outputs.macd || ind.outputs.u || ind.outputs.expansion;
            if (series) {
                // Find min/max values in visible window to auto scale this subpane
                let minV = Infinity;
                let maxV = -Infinity;

                if (ind.type === 'edl') {
                    minV = 0.0;
                    maxV = 1.0;
                } else if (ind.type === 'rsi') {
                    minV = 0.0;
                    maxV = 100.0;
                } else if (ind.type === 'volume') {
                    minV = 0.0;
                    for (let i = minIdx; i <= maxIdx; i++) {
                        const v = series[i];
                        if (v !== null && v !== undefined) {
                            maxV = Math.max(maxV, v);
                        }
                    }
                } else if (ind.type === 'macd') {
                    for (let i = minIdx; i <= maxIdx; i++) {
                        const m = ind.outputs.macd[i];
                        const s = ind.outputs.signal[i];
                        const h = ind.outputs.histogram[i];
                        if (m !== null) { minV = Math.min(minV, m); maxV = Math.max(maxV, m); }
                        if (s !== null) { minV = Math.min(minV, s); maxV = Math.max(maxV, s); }
                        if (h !== null) { minV = Math.min(minV, h); maxV = Math.max(maxV, h); }
                    }
                } else {
                    for (let i = minIdx; i <= maxIdx; i++) {
                        const v = series[i];
                        if (v !== null && v !== undefined) {
                            minV = Math.min(minV, v);
                            maxV = Math.max(maxV, v);
                        }
                    }
                }

                if (minV === Infinity) minV = 0.0;
                if (maxV === -Infinity) maxV = 1.0;
                const range = maxV - minV || 1.0;

                const getSubpaneY = (val) => {
                    const pct = (val - minV) / range;
                    return currentYStart + this.subpaneHeight - 5 - pct * (this.subpaneHeight - 10);
                };

                // Draw horizontal guide lines
                this.ctx.strokeStyle = 'rgba(255,255,255,0.015)';
                this.ctx.lineWidth = 1.0;
                
                if (ind.type === 'edl') {
                    // EDL sub-pane: fixed 0.0-1.0 scale, dashed refusal line at 0.50
                    const y50 = getSubpaneY(0.50);
                    this.ctx.save();
                    this.ctx.strokeStyle = '#f87171';
                    this.ctx.lineWidth = 1.0;
                    this.ctx.setLineDash([4, 4]);
                    this.ctx.beginPath(); this.ctx.moveTo(0, y50); this.ctx.lineTo(this.plotWidth, y50); this.ctx.stroke();
                    this.ctx.restore();
                    this.ctx.fillStyle = '#475569';
                    this.ctx.font = '8px monospace';
                    this.ctx.fillText("0.50", this.plotWidth + 5, y50);
                    this.ctx.fillText("1.0", this.plotWidth + 5, getSubpaneY(1.0));
                    this.ctx.fillText("0.0", this.plotWidth + 5, getSubpaneY(0.0));
                } else if (ind.type === 'cvd') {
                    // CVD zero baseline
                    const y0 = getSubpaneY(0.0);
                    this.ctx.save();
                    this.ctx.strokeStyle = 'rgba(255, 255, 255, 0.2)';
                    this.ctx.lineWidth = 1.0;
                    this.ctx.setLineDash([3, 3]);
                    this.ctx.beginPath(); this.ctx.moveTo(0, y0); this.ctx.lineTo(this.plotWidth, y0); this.ctx.stroke();
                    this.ctx.restore();
                    this.ctx.fillStyle = '#475569';
                    this.ctx.font = '8px monospace';
                    this.ctx.fillText("0", this.plotWidth + 5, y0);
                } else if (ind.type === 'rsi') {
                    // Draw 30 and 70 lines
                    const y30 = getSubpaneY(30.0);
                    const y70 = getSubpaneY(70.0);
                    this.ctx.beginPath(); this.ctx.moveTo(0, y30); this.ctx.lineTo(this.plotWidth, y30); this.ctx.stroke();
                    this.ctx.beginPath(); this.ctx.moveTo(0, y70); this.ctx.lineTo(this.plotWidth, y70); this.ctx.stroke();

                    this.ctx.fillStyle = '#475569';
                    this.ctx.font = '8px monospace';
                    this.ctx.fillText("70", this.plotWidth + 5, y70);
                    this.ctx.fillText("30", this.plotWidth + 5, y30);
                } else {
                    // Draw middle value line
                    const midY = getSubpaneY((minV + maxV) / 2.0);
                    this.ctx.beginPath(); this.ctx.moveTo(0, midY); this.ctx.lineTo(this.plotWidth, midY); this.ctx.stroke();
                }

                // Render lines
                if (ind.type === 'edl') {
                    // EDL sub-pane: cyan histogram for VOL_EXPANSION + tiered u(t) line
                    const expansion = ind.outputs.expansion;
                    const uSeries = ind.outputs.u || ind.outputs.value;
                    // 1) VOL_EXPANSION cyan bars / area fill (behind)
                    if (expansion) {
                        for (let i = minIdx; i <= maxIdx; i++) {
                            if (this._isGapBar(i)) continue;
                            const v = expansion[i];
                            if (v !== null && v !== undefined) {
                                const x = this.barToX(i);
                                const yZero = getSubpaneY(0.0);
                                const yVal = getSubpaneY(Math.min(1, Math.max(0, v)));
                                const colW = Math.max(1, this.viewport.pixelsPerBar - 2);
                                this.ctx.fillStyle = 'rgba(59, 130, 246, 0.22)';
                                this.ctx.fillRect(x - colW/2, yVal, colW, Math.max(1, yZero - yVal));
                                this.ctx.fillStyle = 'rgba(59, 130, 246, 0.5)';
                                this.ctx.fillRect(x - colW/2, yVal, colW, 1.5);
                            }
                        }
                    }
                    // 2) Uncertainty u(t) tiered line: green <0.35, orange 0.35-0.50, red >0.50
                    if (uSeries) {
                        for (let i = minIdx; i < maxIdx; i++) {
                            const v1 = uSeries[i];
                            const v2 = uSeries[i+1];
                            if (v1 === null || v1 === undefined || v2 === null || v2 === undefined) continue;
                            if (this._isGapBar(i) || this._isGapBar(i+1)) continue;
                            const x1 = this.barToX(i);
                            const x2 = this.barToX(i+1);
                            const y1 = getSubpaneY(v1);
                            const y2 = getSubpaneY(v2);
                            const avg = (v1 + v2) / 2;
                            let col = '#10b981';
                            if (avg > 0.50) col = '#f43f5e';
                            else if (avg >= 0.35) col = '#f59e0b';
                            this.ctx.strokeStyle = col;
                            this.ctx.lineWidth = 1.6;
                            this.ctx.beginPath();
                            this.ctx.moveTo(x1, y1);
                            this.ctx.lineTo(x2, y2);
                            this.ctx.stroke();
                        }
                        // Dots at points for last visible
                        this.ctx.fillStyle = '#cbd5e1';
                        for (let i = minIdx; i <= maxIdx; i++) {
                            const v = uSeries[i];
                            if (v === null || v === undefined) continue;
                            if (this._isGapBar(i)) continue;
                            const x = this.barToX(i);
                            const y = getSubpaneY(v);
                            this.ctx.beginPath();
                            this.ctx.arc(x, y, 1.3, 0, Math.PI*2);
                            this.ctx.fill();
                        }
                    }
                } else if (ind.type === 'macd') {
                    // MACD Line
                    this.ctx.strokeStyle = ind.style.color;
                    this.ctx.lineWidth = 1.2;
                    this.ctx.beginPath();
                    let first = true;
                    for (let i = minIdx; i <= maxIdx; i++) {
                        if (this._isGapBar(i)) {
                            this.ctx.stroke();
                            this.ctx.beginPath();
                            first = true;
                            continue;
                        }
                        const v = ind.outputs.macd[i];
                        if (v !== null) {
                            const x = this.barToX(i);
                            const y = getSubpaneY(v);
                            if (first) { this.ctx.moveTo(x, y); first = false; }
                            else this.ctx.lineTo(x, y);
                        }
                    }
                    this.ctx.stroke();

                    // Signal Line
                    this.ctx.strokeStyle = '#f43f5e';
                    this.ctx.lineWidth = 1.2;
                    this.ctx.beginPath();
                    first = true;
                    for (let i = minIdx; i <= maxIdx; i++) {
                        if (this._isGapBar(i)) {
                            this.ctx.stroke();
                            this.ctx.beginPath();
                            first = true;
                            continue;
                        }
                        const v = ind.outputs.signal[i];
                        if (v !== null) {
                            const x = this.barToX(i);
                            const y = getSubpaneY(v);
                            if (first) { this.ctx.moveTo(x, y); first = false; }
                            else this.ctx.lineTo(x, y);
                        }
                    }
                    this.ctx.stroke();

                    // Histogram Columns
                    for (let i = minIdx; i <= maxIdx; i++) {
                        if (this._isGapBar(i)) continue;
                        const v = ind.outputs.histogram[i];
                        if (v !== null) {
                            const x = this.barToX(i);
                            const yZero = getSubpaneY(0.0);
                            const yVal = getSubpaneY(v);
                            this.ctx.fillStyle = v >= 0 ? 'rgba(8, 153, 129, 0.4)' : 'rgba(242, 54, 69, 0.4)';
                            const colW = Math.max(1, this.viewport.pixelsPerBar - 3);
                            this.ctx.fillRect(x - colW/2, Math.min(yZero, yVal), colW, Math.max(1, Math.abs(yZero - yVal)));
                        }
                    }
                } else if (ind.type === 'volume') {
                    for (let i = minIdx; i <= maxIdx; i++) {
                        if (this._isGapBar(i)) continue;
                        const v = series[i];
                        if (v !== null) {
                            const x = this.barToX(i);
                            const yZero = getSubpaneY(0.0);
                            const yVal = getSubpaneY(v);
                            
                            const isUp = this.bars[i].close >= this.bars[i].open;
                            this.ctx.fillStyle = isUp ? 'rgba(8, 153, 129, 0.3)' : 'rgba(242, 54, 69, 0.3)';
                            const colW = Math.max(1, this.viewport.pixelsPerBar - 3);
                            this.ctx.fillRect(x - colW/2, yVal, colW, Math.max(1, yZero - yVal));
                        }
                    }
                } else if (ind.type === 'cvd') {
                    const yZero = getSubpaneY(0.0);
                    // 1. Area fill
                    this.ctx.beginPath();
                    let areaStarted = false;
                    for (let i = minIdx; i <= maxIdx; i++) {
                        if (this._isGapBar(i)) continue;
                        const v = series[i];
                        if (v !== null && v !== undefined) {
                            const x = this.barToX(i);
                            const y = getSubpaneY(v);
                            if (!areaStarted) {
                                this.ctx.moveTo(x, yZero);
                                this.ctx.lineTo(x, y);
                                areaStarted = true;
                            } else {
                                this.ctx.lineTo(x, y);
                            }
                        }
                    }
                    if (areaStarted) {
                        const lastBarX = this.barToX(maxIdx);
                        this.ctx.lineTo(lastBarX, yZero);
                        this.ctx.closePath();
                        this.ctx.fillStyle = 'rgba(56, 189, 248, 0.14)';
                        this.ctx.fill();
                    }

                    // 2. CVD Line
                    this.ctx.strokeStyle = ind.style.color || '#38bdf8';
                    this.ctx.lineWidth = 1.6;
                    this.ctx.beginPath();
                    let first = true;
                    for (let i = minIdx; i <= maxIdx; i++) {
                        if (this._isGapBar(i)) {
                            this.ctx.stroke();
                            this.ctx.beginPath();
                            first = true;
                            continue;
                        }
                        const v = series[i];
                        if (v !== null && v !== undefined) {
                            const x = this.barToX(i);
                            const y = getSubpaneY(v);
                            if (first) { this.ctx.moveTo(x, y); first = false; }
                            else this.ctx.lineTo(x, y);
                        }
                    }
                    this.ctx.stroke();

                    // 3. Divergence markers on subpane curve
                    if (ind.divergences && ind.divergences.length > 0) {
                        ind.divergences.forEach(dv => {
                            if (dv.barIndex >= minIdx && dv.barIndex <= maxIdx) {
                                const x = this.barToX(dv.barIndex);
                                const v = series[dv.barIndex];
                                if (v !== null && v !== undefined) {
                                    const y = getSubpaneY(v);
                                    this.ctx.font = '900 11px sans-serif';
                                    this.ctx.textAlign = 'center';
                                    if (dv.type === 'trap_sellers') {
                                        this.ctx.fillStyle = '#10b981';
                                        this.ctx.fillText('▲', x, y + 12);
                                    } else {
                                        this.ctx.fillStyle = '#f43f5e';
                                        this.ctx.fillText('▼', x, y - 5);
                                    }
                                }
                            }
                        });
                    }
                } else {
                    // Regular RSI / Single Line outputs
                    this.ctx.strokeStyle = ind.style.color;
                    this.ctx.lineWidth = ind.style.width;
                    this.ctx.beginPath();
                    let first = true;
                    for (let i = minIdx; i <= maxIdx; i++) {
                        if (this._isGapBar(i)) {
                            this.ctx.stroke();
                            this.ctx.beginPath();
                            first = true;
                            continue;
                        }
                        const v = series[i];
                        if (v !== null && v !== undefined) {
                            const x = this.barToX(i);
                            const y = getSubpaneY(v);
                            if (first) { this.ctx.moveTo(x, y); first = false; }
                            else this.ctx.lineTo(x, y);
                        }
                    }
                    this.ctx.stroke();
                }

                // Render indicator metadata tag overlay in subpane corner
                this.ctx.fillStyle = '#94a3b8';
                this.ctx.font = '8px sans-serif';
                this.ctx.textAlign = 'left';
                this.ctx.fillText(`${ind.type.toUpperCase()}(${Object.values(ind.inputs).join(',')})`, 10, currentYStart + 12);
            }

            currentYStart += this.subpaneHeight;
        });
    }

    drawDrawings() {
        this.drawings.drawings.forEach(d => {
            if (d.metadata.visible) {
                d.draw(this.ctx, this);
                if (d.isSelected) {
                    const handles = d.getHandles(this);
                    handles.forEach(h => {
                        this.ctx.fillStyle = '#ffffff';
                        this.ctx.strokeStyle = '#2563eb';
                        this.ctx.lineWidth = 1.5;
                        this.ctx.beginPath();
                        this.ctx.arc(h.x, h.y, h.radius, 0, 2 * Math.PI);
                        this.ctx.fill();
                        this.ctx.stroke();
                    });
                }
            }
        });
    }

    drawCrosshairs() {
        // Only render while the cursor is inside the chart canvas and no
        // drag interaction (pan/draw/order-line) is in progress.
        if (!this.crosshairActive) return;
        if (this.interactionState !== 'Idle') return;
        if (this.crosshairX < 0 || this.crosshairY < 0) return;
        if (this.crosshairX > this.plotWidth || this.crosshairY > this.mainPlotHeight) return;
        if (!this.bars || this.bars.length === 0) return;

        const ctx = this.ctx;
        const subTotal = this.subpanes.length * this.subpaneHeight;
        const fullPlotHeight = this.mainPlotHeight + subTotal;

        // Snap the VERTICAL crosshair to the nearest bar center (TradingView
        // magnet behavior) so the time label maps to an exact candle.
        const nearestBarIdx = Math.max(0, Math.min(this.bars.length - 1, Math.round(this.xToBar(this.crosshairX))));
        const snappedX = this.barToX(nearestBarIdx);
        // Horizontal line stays freely movable for precise price inspection.
        const snappedY = this.crosshairY;

        // Subtle modern dashed lines — visible but non-obstructive.
        ctx.save();
        ctx.strokeStyle = 'rgba(150, 165, 196, 0.35)';
        ctx.lineWidth = 1.0;
        ctx.setLineDash([3, 3]);
        ctx.beginPath();
        ctx.moveTo(snappedX, 0);
        ctx.lineTo(snappedX, fullPlotHeight);
        ctx.stroke();
        ctx.beginPath();
        ctx.moveTo(0, snappedY);
        ctx.lineTo(this.plotWidth, snappedY);
        ctx.stroke();
        ctx.restore();

        // ---- Right-side PRICE pill (aligns with horizontal crosshair) ----
        const price = this.yToPrice(snappedY);
        const digits = this.priceDigits();
        const priceText = price.toFixed(digits);
        ctx.font = '600 11px "JetBrains Mono", monospace';
        const priceW = ctx.measureText(priceText).width;
        const priceH = 16;
        const pillX = this.plotWidth;
        let pillY = snappedY - priceH / 2;
        pillY = Math.max(0, Math.min(this.mainPlotHeight - priceH, pillY));

        ctx.fillStyle = 'rgba(37, 99, 235, 0.95)';
        ctx.fillRect(pillX, pillY, this.viewport.rightAxisWidth, priceH);
        ctx.fillStyle = '#ffffff';
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        ctx.fillText(priceText, pillX + this.viewport.rightAxisWidth / 2, pillY + priceH / 2 + 0.5);

        // ---- Bottom TIME pill (aligns with vertical crosshair) ----
        const tLabel = this.crosshairTimeLabel(nearestBarIdx);
        ctx.font = '600 10px "JetBrains Mono", monospace';
        const tW = ctx.measureText(tLabel).width;
        const tH = this.viewport.bottomAxisHeight;
        let tx = snappedX - tW / 2 - 4;
        tx = Math.max(2, Math.min(this.plotWidth - tW - 10, tx));

        ctx.fillStyle = 'rgba(37, 99, 235, 0.95)';
        ctx.fillRect(tx, fullPlotHeight, tW + 8, tH);
        ctx.fillStyle = '#ffffff';
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        ctx.fillText(tLabel, tx + (tW + 8) / 2, fullPlotHeight + tH / 2);
    }

    drawPriceAxis() {
        const fullTotalHeight = this.mainPlotHeight + (this.subpanes.length * this.subpaneHeight);

        this.ctx.fillStyle = '#161922';
        this.ctx.fillRect(this.plotWidth, 0, this.viewport.rightAxisWidth, fullTotalHeight);

        this.ctx.strokeStyle = '#282c37';
        this.ctx.lineWidth = 1.0;
        this.ctx.beginPath();
        this.ctx.moveTo(this.plotWidth, 0);
        this.ctx.lineTo(this.plotWidth, fullTotalHeight);
        this.ctx.stroke();

        const minPrice = this.yToPrice(this.mainPlotHeight);
        const maxPrice = this.yToPrice(0);
        const step = this.nicePriceStep(minPrice, maxPrice);
        const digits = this.priceDigits();
        const axisRightX = this.viewport.chartWidth - 6;

        this.ctx.textAlign = 'right';
        this.ctx.textBaseline = 'middle';

        if (step > 0 && isFinite(minPrice) && isFinite(maxPrice)) {
            const lowP = Math.min(minPrice, maxPrice);
            const highP = Math.max(minPrice, maxPrice);
            const firstLinePrice = Math.ceil(lowP / step) * step;
            for (let p = firstLinePrice; p <= highP; p += step) {
                const y = this.priceToY(p);
                if (y < 8 || y > this.mainPlotHeight - 8) continue;

                // Pip-style: larger main figures + smaller last digit.
                const full = p.toFixed(digits);
                const main = full.slice(0, -1);
                const pip = full.slice(-1);

                this.ctx.font = '400 8px "JetBrains Mono", monospace';
                this.ctx.fillStyle = '#64748b';
                this.ctx.fillText(pip, axisRightX, y + 1);

                const pipW = this.ctx.measureText(pip).width;
                this.ctx.font = '400 11px "JetBrains Mono", monospace';
                this.ctx.fillStyle = '#94a3b8';
                this.ctx.fillText(main, axisRightX - pipW - 1, y);
            }
        }

        // Active price: horizontal line + flush right price pill with live candle countdown.
        if (this.bars.length > 0) {
            const curBarIdx = (this.replayActive && this.replayIndex !== null)
                ? Math.min(this.replayIndex, this.bars.length - 1)
                : this.bars.length - 1;
            const activeBar = this.bars[curBarIdx];
            const lastClose = activeBar ? Number(activeBar.close) : 0;
            const yClose = this.priceToY(lastClose);
            if (isFinite(yClose) && lastClose > 0) {
                const isBull = activeBar && activeBar.close >= activeBar.open;
                const pillColor = isBull ? '#10b981' : '#f43f5e';

                if (yClose >= 0 && yClose <= this.mainPlotHeight) {
                    this.ctx.strokeStyle = isBull ? 'rgba(16, 185, 129, 0.55)' : 'rgba(244, 63, 94, 0.55)';
                    this.ctx.lineWidth = 1.0;
                    this.ctx.beginPath();
                    this.ctx.moveTo(0, yClose);
                    this.ctx.lineTo(this.plotWidth, yClose);
                    this.ctx.stroke();
                }

                const full = lastClose.toFixed(digits);
                const main = full.slice(0, -1);
                const pip = full.slice(-1);

                const pillX = this.plotWidth;
                const pillW = this.viewport.rightAxisWidth;
                const countdownText = this.getBarCountdownText();
                const hasCountdown = !!countdownText;

                const pillH = hasCountdown ? 28 : 18;
                let pillY = hasCountdown ? yClose - 14 : yClose - 9;
                pillY = Math.max(0, Math.min(this.mainPlotHeight - pillH, pillY));

                this.ctx.fillStyle = pillColor;
                if (typeof this.ctx.roundRect === 'function') {
                    this.ctx.beginPath();
                    try {
                        this.ctx.roundRect(pillX, pillY, pillW, pillH, [3, 0, 0, 3]);
                    } catch (e) {
                        this.ctx.roundRect(pillX, pillY, pillW, pillH, 3);
                    }
                    this.ctx.fill();
                } else {
                    this.ctx.fillRect(pillX, pillY, pillW, pillH);
                }

                if (hasCountdown) {
                    // Line 1: Active Price
                    const line1Y = pillY + 8;
                    this.ctx.fillStyle = '#ffffff';
                    this.ctx.font = '700 8px "JetBrains Mono", monospace';
                    this.ctx.textAlign = 'right';
                    this.ctx.fillText(pip, axisRightX, line1Y + 1);

                    const pipW = this.ctx.measureText(pip).width;
                    this.ctx.font = '700 11px "JetBrains Mono", monospace';
                    this.ctx.fillText(main, axisRightX - pipW - 1, line1Y);

                    // Line 2: Candle Countdown Timer (e.g. 54:29 or 00:43)
                    const line2Y = pillY + 20;
                    this.ctx.fillStyle = 'rgba(255, 255, 255, 0.92)';
                    this.ctx.font = '600 9.5px "JetBrains Mono", monospace';
                    this.ctx.fillText(countdownText, axisRightX, line2Y);
                } else {
                    this.ctx.fillStyle = '#ffffff';
                    this.ctx.font = '700 8px "JetBrains Mono", monospace';
                    this.ctx.textAlign = 'right';
                    this.ctx.fillText(pip, axisRightX, yClose + 1);

                    const pipW = this.ctx.measureText(pip).width;
                    this.ctx.font = '700 11px "JetBrains Mono", monospace';
                    this.ctx.fillText(main, axisRightX - pipW - 1, yClose);
                }
            }
        }
    }

    drawTimeAxis() {
        const fullTotalHeight = this.mainPlotHeight + (this.subpanes.length * this.subpaneHeight);

        this.ctx.fillStyle = '#161922';
        this.ctx.fillRect(0, fullTotalHeight, this.viewport.chartWidth, this.viewport.bottomAxisHeight);

        this.ctx.strokeStyle = '#282c37';
        this.ctx.lineWidth = 1.0;
        this.ctx.beginPath();
        this.ctx.moveTo(0, fullTotalHeight);
        this.ctx.lineTo(this.viewport.chartWidth, fullTotalHeight);
        this.ctx.stroke();

        if (!this.bars || this.bars.length === 0) return;

        const indexInterval = this.axisIndexInterval();
        const startSlot = Math.floor(this.slotAtX(0));
        const endSlot = Math.ceil(this.slotAtX(this.plotWidth));
        const spanMs = Math.max(1, this.slotToTime(endSlot) - this.slotToTime(startSlot));

        this.ctx.fillStyle = '#94a3b8';
        this.ctx.font = '400 10px "JetBrains Mono", monospace';
        this.ctx.textAlign = 'center';
        this.ctx.textBaseline = 'middle';
        const axisMidY = fullTotalHeight + this.viewport.bottomAxisHeight / 2;

        const firstSlot = Math.max(0, Math.ceil(startSlot / indexInterval) * indexInterval);
        let prevLabelEndX = -Infinity;

        for (let slot = firstSlot; slot <= endSlot; slot += indexInterval) {
            const x = this.slotToX(slot);
            if (x < 8 || x > this.plotWidth - 8) continue;

            const label = this.formatTimeLabel(this.slotToTime(slot), spanMs);
            const labelW = this.ctx.measureText(label).width;
            const halfW = labelW / 2;
            if (x - halfW < prevLabelEndX) continue;

            // Tick mark + label.
            this.ctx.strokeStyle = 'rgba(148, 163, 184, 0.4)';
            this.ctx.lineWidth = 1.0;
            this.ctx.beginPath();
            this.ctx.moveTo(x, fullTotalHeight);
            this.ctx.lineTo(x, fullTotalHeight + 4);
            this.ctx.stroke();

            this.ctx.fillStyle = '#94a3b8';
            this.ctx.fillText(label, x, axisMidY);

            prevLabelEndX = x + halfW + 8;
        }
    }

    drawHUD() {
        this.drawFeedIntegrityBadge();
    }

    drawFeedIntegrityBadge() {
        const ctx = this.ctx;
        ctx.save();
        ctx.font = '600 10px "JetBrains Mono", monospace';

        const startX = 14;
        const startY = 10;

        let heapMb = 'N/A';
        if (typeof performance !== 'undefined' && performance.memory && performance.memory.usedJSHeapSize) {
            heapMb = (performance.memory.usedJSHeapSize / (1024 * 1024)).toFixed(1);
        }
        const fpsVal = this.fps || 60;
        const ftVal = (this.frameTimeMs || 0).toFixed(1);
        const pingVal = this.wsPingMs || 0;
        const telemText = `FPS: ${fpsVal} (${ftVal}ms) | PING: ${pingVal}ms | HEAP: ${heapMb}MB`;
        const telemColor = (fpsVal >= 50 && (this.frameTimeMs || 0) <= 16.6) ? '#38bdf8' : (fpsVal >= 30 ? '#f59e0b' : '#ef4444');
        const telemBg = 'rgba(15, 23, 42, 0.85)';

        const padX = 8;
        const w = ctx.measureText(telemText).width + padX * 2 + 12;
        const h = 18;
        ctx.fillStyle = telemBg;
        ctx.strokeStyle = telemColor;
        ctx.lineWidth = 1;
        ctx.beginPath();
        if (ctx.roundRect) ctx.roundRect(startX, startY, w, h, 4);
        else ctx.rect(startX, startY, w, h);
        ctx.fill();
        ctx.stroke();

        // Status indicator dot
        ctx.fillStyle = telemColor;
        ctx.beginPath();
        ctx.arc(startX + 9, startY + h / 2, 3.5, 0, Math.PI * 2);
        ctx.fill();

        ctx.fillStyle = '#f8fafc';
        ctx.textAlign = 'left';
        ctx.textBaseline = 'middle';
        ctx.fillText(telemText, startX + 18, startY + h / 2);

        ctx.restore();
    }

    drawFollowPriceButton() {
        if (!this.replayActive || this.autoAnchorPrice) return;
        const ctx = this.ctx;
        const btnW = 124;
        const btnH = 26;
        const btnX = this.plotWidth - btnW - 14;
        const btnY = this.mainPlotHeight - btnH - 12;

        ctx.save();
        ctx.fillStyle = 'rgba(15, 23, 42, 0.90)';
        ctx.strokeStyle = '#3b82f6';
        ctx.lineWidth = 1.2;
        ctx.shadowColor = 'rgba(0, 0, 0, 0.4)';
        ctx.shadowBlur = 6;
        ctx.beginPath();
        if (ctx.roundRect) ctx.roundRect(btnX, btnY, btnW, btnH, 5);
        else ctx.rect(btnX, btnY, btnW, btnH);
        ctx.fill();
        ctx.stroke();

        ctx.shadowBlur = 0;
        ctx.fillStyle = '#60a5fa';
        ctx.font = 'bold 11px system-ui, -apple-system, sans-serif';
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        ctx.fillText('🎯 Recenter Price', btnX + btnW / 2, btnY + btnH / 2);
        ctx.restore();
    }
}

// Auto-initialize instance
(function initCanvasEngine() {
    function start() {
        if (!window.orderFlowChartInstance && document.getElementById('terminal-candlestick-chart')) {
            window.orderFlowChartInstance = new OrderFlowChart('terminal-candlestick-chart');
            console.log("Apex Core ChartEngine with Indicators initialized.");
            // Restore saved indicators if present
            if (typeof window.restoreIndicatorsState === 'function') {
                window.restoreIndicatorsState();
            }
            // Start regime polling after chart loads
            if (typeof window.startRegimePolling === 'function') {
                window.startRegimePolling(10000);
            }
        }
    }
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', start);
    } else {
        setTimeout(start, 50);
    }
})();
