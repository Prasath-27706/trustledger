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
            'arrow': ArrowPlugin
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
            'edl': EDLPlugin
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
            futureMargin: 15
        };

        this.symbol = 'EURUSD';
        this.timeframe = '1m';
        this.chartType = 'candles'; // Default TradingView chart type
        const _savedSym = (typeof localStorage !== 'undefined') ? localStorage.getItem('trustledger_active_symbol') : null;
        const _savedTf = (typeof localStorage !== 'undefined') ? localStorage.getItem('trustledger_active_timeframe') : null;
        const _savedType = (typeof localStorage !== 'undefined') ? localStorage.getItem('trustledger_active_chart_type') : null;

        this.symbol = _savedSym || 'EURUSD';
        this.timeframe = _savedTf || '1m';
        this.chartType = _savedType || 'candles'; // Default TradingView chart type
        this._forceFitNext = true;
        this.bars = [];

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

        this.fetchHistoricalData();
        this.resizeCanvas();
        this.setupListeners();
        this.initBclWebSocket();
        this.fitToScreen();

        this.animationLoop = this.animationLoop.bind(this);
        requestAnimationFrame(this.animationLoop);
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
            }
        } else if (tfMs > 0) {
            const currentBucketMs = Math.floor(tickMs / tfMs) * tfMs;
            let lastBarMs = 0;
            if (lastBar.timestamp) {
                let tsStr = String(lastBar.timestamp).trim().replace(' ', 'T');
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
                }
            } else {
                lastBar.close = price;
                lastBar.high = Math.max(lastBar.high, price);
                lastBar.low = Math.min(lastBar.low, price);
                lastBar.volume = (lastBar.volume || 0) + Number(tick.size || 1);
            }
        }

        const priceTag = document.getElementById('header-last-price');
        if (priceTag) priceTag.textContent = price.toFixed(price < 10 ? 5 : 2);

        this.draw();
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

    priceToY(price) {
        const centerY = this.mainPlotHeight / 2.0;
        if (this.viewport.logarithmicScale) {
            const logPrice = Math.log(price);
            const logCenter = Math.log(this.viewport.centerPrice);
            return centerY - (logPrice - logCenter) * this.viewport.pixelsPerPrice * this.viewport.centerPrice;
        }
        return centerY - (price - this.viewport.centerPrice) * this.viewport.pixelsPerPrice;
    }

    yToPrice(y) {
        const centerY = this.mainPlotHeight / 2.0;
        if (this.viewport.logarithmicScale) {
            const logCenter = Math.log(this.viewport.centerPrice);
            const logPrice = logCenter - (y - centerY) / (this.viewport.pixelsPerPrice * this.viewport.centerPrice);
            return Math.exp(logPrice);
        }
        return this.viewport.centerPrice - (y - centerY) / this.viewport.pixelsPerPrice;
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
            const midTime = new Date(this.bars[mid].timestamp).getTime();
            if (midTime === time) return mid;
            if (midTime < time) low = mid + 1;
            else high = mid - 1;
        }
        return low;
    }


    barToTime(index) {
        if (!this.bars || this.bars.length === 0) return Date.now();
        if (index < 0) {
            const firstTime = new Date(this.bars[0].timestamp.replace(' ', 'T') + 'Z').getTime();
            const interval = this.getTimeframeMs();
            return firstTime + index * interval;
        }
        if (index >= this.bars.length) {
            const lastTime = new Date(this.bars[this.bars.length - 1].timestamp.replace(' ', 'T') + 'Z').getTime();
            const interval = this.getTimeframeMs();
            return lastTime + (index - (this.bars.length - 1)) * interval;
        }
        const roundedIdx = Math.max(0, Math.min(this.bars.length - 1, Math.round(index)));
        return new Date(this.bars[roundedIdx].timestamp.replace(' ', 'T') + 'Z').getTime();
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

    fitToScreen() {
        if (!this.bars || this.bars.length === 0) return;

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
            const lastClose = (this.bars && this.bars.length > 0) ? Number(this.bars[this.bars.length - 1].close) : 1.1595;
            const base = (!isNaN(lastClose) && lastClose > 0) ? lastClose : 1.1595;
            minPrice = base - 0.0020;
            maxPrice = base + 0.0020;
            minPrice = base - spreadEps;
            maxPrice = base + spreadEps;
        } else if (minPrice >= maxPrice) {
            minPrice = minPrice - 0.0020;
            maxPrice = maxPrice + 0.0020;
            minPrice = minPrice - spreadEps;
            maxPrice = maxPrice + spreadEps;
        }

        const priceRange = (maxPrice - minPrice) || 0.0020;
        const priceRange = (maxPrice - minPrice) || spreadEps;
        const padding = priceRange * 0.15;
        const adjustedMin = minPrice - padding;
        const adjustedMax = maxPrice + padding;

        const plotW = Math.max(100, this.plotWidth);
        const plotH = Math.max(100, this.mainPlotHeight);

        this.viewport.pixelsPerBar = Math.max(4.0, Math.min(100.0, plotW / 45.0));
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
        this._sendSubscribe();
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
        this.latestL2Depth = { bids, asks, timestamp: Date.now() };

        // If footprint chart is active, inject L2 depth into the last bar's footprint
        if (this.chartType === 'footprint') {
            const lastBar = this.bars[this.bars.length - 1];
            if (lastBar) {
                if (!lastBar.footprint) lastBar.footprint = {};
                const rungStep = this._getFootprintRungStep(Number(lastBar.low), Number(lastBar.high));
                if (bids && bids.length) {
                    bids.slice(0, 10).forEach(b => {
                        const p = Number(b[0]);
                        const s = Number(b[1]) || 0;
                        if (!isNaN(p)) {
                            const bucket = this._toFootprintBucket(p, rungStep);
                            if (!lastBar.footprint[bucket]) lastBar.footprint[bucket] = { bid: 0, ask: 0 };
                            lastBar.footprint[bucket].bid = Math.max(lastBar.footprint[bucket].bid, s);
                        }
                    });
                }
                if (asks && asks.length) {
                    asks.slice(0, 10).forEach(a => {
                        const p = Number(a[0]);
                        const s = Number(a[1]) || 0;
                        if (!isNaN(p)) {
                            const bucket = this._toFootprintBucket(p, rungStep);
                            if (!lastBar.footprint[bucket]) lastBar.footprint[bucket] = { bid: 0, ask: 0 };
                            lastBar.footprint[bucket].ask = Math.max(lastBar.footprint[bucket].ask, s);
                        }
                    });
                }
                this.draw();
            }
        }
    }

    _getFootprintRungStep(low, high) {
        const span = Math.max(0.000001, (high - low));
        const price = (low + high) / 2;
        const targetStep = span / 8; // Aim for ~8 to 12 rungs per candle

        if (price >= 10000) { // BTC etc.
            const steps = [0.5, 1.0, 2.0, 5.0, 10.0, 25.0, 50.0, 100.0];
            return steps.find(s => s >= targetStep) || 50.0;
        } else if (price >= 1000) { // Gold XAUUSD, ETH
            const steps = [0.05, 0.1, 0.25, 0.5, 1.0, 2.0, 5.0];
            return steps.find(s => s >= targetStep) || 2.0;
        } else if (price >= 10) { // Oil, SOL, equities
            const steps = [0.01, 0.02, 0.05, 0.1, 0.25, 0.5, 1.0];
            return steps.find(s => s >= targetStep) || 0.25;
        } else { // FX EURUSD, GBPUSD etc.
            const steps = [0.00001, 0.00002, 0.00005, 0.0001, 0.0002, 0.0005];
            return steps.find(s => s >= targetStep) || 0.0001;
        }
    }

    _toFootprintBucket(price, step) {
        const s = step || this._getFootprintRungStep(price * 0.99, price * 1.01);
        const rounded = Math.round(price / s) * s;
        return rounded.toFixed(price >= 1000 ? 2 : (price >= 1 ? 4 : 5));
    }

    _ensureBarFootprint(bar) {
        if (bar.footprint && Object.keys(bar.footprint).length > 0) return bar.footprint;

        const low = Number(bar.low), high = Number(bar.high);
        const open = Number(bar.open), close = Number(bar.close);
        const rawVol = Number(bar.volume) || (bar.tick_volume ? Number(bar.tick_volume) : 50);
        // Normalize volume scale so each candle has roughly 1,200 to 5,000 total volume like DeepCharts
        const totalVol = rawVol < 200 ? rawVol * 30 : (rawVol < 800 ? rawVol * 6 : rawVol);
        const rungStep = this._getFootprintRungStep(low, high);

        const fp = {};
        const isBull = close >= open;
        const rungs = [];

        // Build sorted descending rungs (high down to low)
        for (let p = high; p >= low - rungStep * 0.2; p -= rungStep) {
            const bucketStr = p.toFixed(high >= 1000 ? 2 : (high >= 1 ? 4 : 5));
            rungs.push({ price: p, key: bucketStr });
        }
        if (rungs.length === 0) {
            const key = close.toFixed(high >= 1000 ? 2 : (high >= 1 ? 4 : 5));
            rungs.push({ price: close, key });
        }

        // Intra-bar volume profile: Bell-shaped curve with peak near POC
        const pocPrice = isBull ? (open * 0.35 + close * 0.65) : (open * 0.65 + close * 0.35);
        let sumWeights = 0;
        const weights = rungs.map(r => {
            const dist = Math.abs(r.price - pocPrice);
            const w = Math.exp(-Math.pow(dist / (rungStep * 2.2 + 0.000001), 1.5));
            sumWeights += w;
            return w;
        });

        rungs.forEach((r, idx) => {
            const rungVol = Math.max(12, Math.round(totalVol * (weights[idx] / (sumWeights || 1))));
            let buyRatio = isBull ? 0.54 : 0.46;
            if (r.price > pocPrice) buyRatio += 0.12;
            else buyRatio -= 0.12;

            // Micro-variance for natural market order flow
            const pseudoRand = (Math.sin(r.price * 10000 + idx) + 1) / 2;
            buyRatio += (pseudoRand - 0.5) * 0.25;
            buyRatio = Math.max(0.14, Math.min(0.86, buyRatio));

            const askVol = Math.max(1, Math.round(rungVol * buyRatio));
            const bidVol = Math.max(1, Math.round(rungVol * (1 - buyRatio)));
            fp[r.key] = { bid: bidVol, ask: askVol };
        });

        bar.footprint = fp;
        return fp;
    }

    addTick(price, bidVol, askVol, size, side) {
        if (this.bars.length === 0) return;
        if (this.replayActive) return;
        // Live ticks must never mutate the chart while a backtest is active,
        // even during select mode (replayActive is false there).
        if (window.isBacktestMode && window.isBacktestMode()) return;
        const lastBar = this.bars[this.bars.length - 1];

        lastBar.high = Math.max(lastBar.high, price);
        lastBar.low = Math.min(lastBar.low, price);
        lastBar.close = price;

        // Maintain footprint profile
        if (!lastBar.footprint) lastBar.footprint = {};
        const rungStep = this._getFootprintRungStep(Number(lastBar.low), Number(lastBar.high));
        const bucket = this._toFootprintBucket(price, rungStep);
        if (!lastBar.footprint[bucket]) {
            lastBar.footprint[bucket] = { bid: 0, ask: 0 };
        }
        const tradeSize = Number(size) || 1;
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

        this.indicators.updateAll(this.bars.length - 1, this.bars);

        if (this.viewport.autoScale) {
            this.runAutoScale();
        }

        if (window.workspaceUIBridgeInstance && typeof window.workspaceUIBridgeInstance.updateActiveTabMetrics === 'function') {
            window.workspaceUIBridgeInstance.updateActiveTabMetrics();
        }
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
                    _bucketTime: bucketTime
                };
            } else {
                currentBucket.high = Math.max(currentBucket.high, b.high);
                currentBucket.low = Math.min(currentBucket.low, b.low);
                currentBucket.close = b.close;
                currentBucket.volume += (b.volume || 0);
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
        fetch(`http://localhost:8000/api/v1/history?symbol=${symbol}&timeframe=${tf}&outputsize=2000`)
            .then(res => res.json())
            .then(data => {
                // If a backtest started while this request was in flight, do
                // NOT overwrite the replay chart with live/latest history.
                if (window.isBacktestMode && window.isBacktestMode()) return;
                if (data.status === 'success' && data.bars && data.bars.length > 0) {
                    const shouldFit = !this.bars || this.bars.length === 0 || this._forceFitNext;
                    this._forceFitNext = false;
                    this.bars = this.resampleBars(data.bars, this.timeframe);
                    this.recalculateIndicators();
                    if (typeof window.updateIndicatorLegend === 'function') {
                        window.updateIndicatorLegend();
                    }
                    if (window.workspaceUIBridgeInstance && typeof window.workspaceUIBridgeInstance.updateActiveTabMetrics === 'function') {
                        window.workspaceUIBridgeInstance.updateActiveTabMetrics();
                    }
                    this.fitToScreen();
                    if (shouldFit) {
                        this.fitToScreen();
                    }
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
                if (this.bars && this.bars.length > 0 && this.viewport.autoScale) {
                if ((!this.bars || this.bars.length === 0 || !this.viewport.pixelsPerBar || this.viewport.pixelsPerBar <= 0) && this.viewport.autoScale) {
                    this.fitToScreen();
                }
            }
        }
    }

    setupListeners() {
        window.addEventListener('resize', () => {
            this.resizeCanvas();
        });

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
                this.canvas.style.cursor = this.activeDrawingTool !== 'cursor' ? 'crosshair' : '';
            }

            if (this.interactionState === 'DraggingOrderLine' && this._draggingOrderLine) {
                const order = this.replayOrders.get(this._draggingOrderLine.ticket);
                if (order) {
                    if (this._draggingOrderLine.type === 'tp') {
                        order.tpPrice = chartCoords.price;
                    } else if (this._draggingOrderLine.type === 'sl') {
                        order.slPrice = chartCoords.price;
                    }
                }
            } else if (this.interactionState === 'Panning') {
                const deltaX = e.clientX - this.startX;
                const deltaY = e.clientY - this.startY;
                this.viewport.centerBarIndex = this.startCenterBar - deltaX / this.viewport.pixelsPerBar;
                this.viewport.centerPrice = this.startCenterPrice + deltaY / this.viewport.pixelsPerPrice;
            } else if (this.interactionState === 'Drawing' && this.drawings.selectedDrawing) {
                this.drawings.selectedDrawing.endBar = snapped.barIndex;
                this.drawings.selectedDrawing.endPrice = snapped.price;
            } else if (this.interactionState === 'DraggingHandle' && this.drawings.selectedDrawing) {
                this.drawings.selectedDrawing.resize(this.draggedHandleId, snapped.barIndex, snapped.price);
            } else if (this.interactionState === 'MovingDrawing' && this.drawings.selectedDrawing) {
                const startPoint = this.screenToChart(this.startX, this.startY);
                const deltaBar = chartCoords.barIndex - startPoint.barIndex;
                const deltaPrice = chartCoords.price - startPoint.price;
                this.drawings.selectedDrawing.startBar = this.initialMoveBar + deltaBar;
                this.drawings.selectedDrawing.startPrice = this.initialMovePrice + deltaPrice;
                this.drawings.selectedDrawing.endBar = this.initialAnchorBar + deltaBar;
                this.drawings.selectedDrawing.endPrice = this.initialAnchorPrice + deltaPrice;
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
            this.interactionState = 'Idle';
            this.draggedHandleId = null;
        };

        this.canvas.addEventListener('mouseup', endInteraction);
        this.canvas.addEventListener('mouseleave', endInteraction);
        // Hide the dynamic crosshair when the cursor leaves the chart area
        // (stale lines/labels must never linger).
        this.canvas.addEventListener('mouseleave', () => {
            this.crosshairActive = false;
        });
        this.canvas.addEventListener('mouseout', () => {
            this.crosshairActive = false;
        });

        this.canvas.addEventListener('wheel', (e) => {
            e.preventDefault();
            const rect = this.canvas.getBoundingClientRect();
            const mouseX = e.clientX - rect.left;
            const mouseY = e.clientY - rect.top;
            const zoomIn = e.deltaY < 0;
            const zoomFactor = zoomIn ? 1.1 : 0.9;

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
                this.viewport.pixelsPerPrice = Math.max(10.0, Math.min(this.viewport.pixelsPerPrice * zoomFactor, 1000000.0));
                const currentPrice = Math.max(0.0001, Math.abs(this.viewport.centerPrice || 1.0));
                const plotH = Math.max(100, this.mainPlotHeight || 450);
                const minPpp = Math.max(1e-6, plotH / (currentPrice * 10.0));
                const maxPpp = 1e8;
                this.viewport.pixelsPerPrice = Math.max(minPpp, Math.min(this.viewport.pixelsPerPrice * zoomFactor, maxPpp));
                this.viewport.centerPrice = priceAnchor - (this.mainPlotHeight / 2.0 - mouseY) / this.viewport.pixelsPerPrice;
                // Manual price scale: autoscale must never overwrite it on
                // later frames or while new bars stream in.
                this.viewport.autoScale = false;
                this.viewport.manualScale = true;
            } else {
                // Time zoom anchored on the display slot under the cursor so
                // the bar under the mouse stays fixed while spacing changes.
                const anchorSlot = this.slotAtX(mouseX);
                const maxBarWidth = this.chartType === 'footprint' ? 180.0 : 120.0;
                this.viewport.pixelsPerBar = Math.max(4.0, Math.min(this.viewport.pixelsPerBar * zoomFactor, maxBarWidth));
                this.viewport.pixelsPerBar = Math.max(0.5, Math.min(this.viewport.pixelsPerBar * zoomFactor, maxBarWidth));
                this.viewport.centerBarIndex = anchorSlot - (mouseX - this.plotWidth / 2.0) / this.viewport.pixelsPerBar;
                if (this.viewport.autoScale) {
                    this.runAutoScale();
                }
            }
        });

        this.canvas.addEventListener('dblclick', (e) => {
            const rect = this.canvas.getBoundingClientRect();
            const mouseX = e.clientX - rect.left;
            const mouseY = e.clientY - rect.top;

            if (this.drawings.selectedDrawing && this.drawings.selectedDrawing.type === 'text') {
                if (this.drawings.selectedDrawing.hitTest(mouseX, mouseY, this)) {
                    const input = prompt("Enter text content:", this.drawings.selectedDrawing.text);
                    if (input !== null) {
                        this.drawings.selectedDrawing.text = input;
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
                minPrice = minPrice - 0.0020;
                maxPrice = maxPrice + 0.0020;
                minPrice = minPrice - spreadEps;
                maxPrice = maxPrice + spreadEps;
            }
            const priceRange = maxPrice - minPrice || 0.0020;
            const priceRange = maxPrice - minPrice || spreadEps;
            const padding = priceRange * 0.10;
            const adjustedMin = minPrice - padding;
            const adjustedMax = maxPrice + padding;
            const plotH = Math.max(100, this.mainPlotHeight);
            this.viewport.centerPrice = (adjustedMin + adjustedMax) / 2.0;
            this.viewport.pixelsPerPrice = plotH / (adjustedMax - adjustedMin);
        }
    }

    animationLoop() {
        if (!this.canvas) return;
        this.resizeCanvas();
        if (this.viewport.autoScale || (this.replayActive && this.autoAnchorPrice)) {
            this.runAutoScale();
        }
        this.updateVisibleRanges();
        this.draw();
        requestAnimationFrame(this.animationLoop);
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
        this.renderChartType();
        
        // Render Overlay indicators (drawn on top of candles)
        this.drawOverlayIndicators();
        
        // Render Subpane indicators (Volume, RSI, MACD, etc. below candles)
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
        this.draw();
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
            if (this.viewport.pixelsPerBar < 75) {
                this.viewport.pixelsPerBar = 80;
            }
            if (this.bars && this.bars.length > 0) {
                // Focus on the rightmost (recent) bars
                this.viewport.centerBarIndex = this.bars.length - 1 - (this.plotWidth / 2) / this.viewport.pixelsPerBar;
            }
            if (this.viewport.autoScale) {
                this.runAutoScale();
            }
        }
        this.draw();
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

        // When zoomed out too far, draw clean candlesticks to prevent overlapping barcode chaos
        if (pixelsPerBar < 44) {
            this.drawCandlesticks();
            return;
        }

        // Spacious candle width with at least 14px clear margin between adjacent candles
        const candleWidth = Math.max(38, Math.min(140, pixelsPerBar - 14));
        const spineWidth = 6;

        for (let i = minIdx; i <= maxIdx; i++) {
            const bar = this.bars[i];
            if (!bar || bar.gap) continue;

            const open = Number(bar.open), high = Number(bar.high), low = Number(bar.low), close = Number(bar.close);
            if (isNaN(open) || isNaN(high) || isNaN(low) || isNaN(close) || high < low) continue;

            const xCenter = this.barToX(i);
            const xLeft = xCenter - candleWidth / 2;
            const xRight = xCenter + candleWidth / 2;
            const yHigh = this.priceToY(high);
            const yLow = this.priceToY(low);
            const yOpen = this.priceToY(open);
            const yClose = this.priceToY(close);

            const isBullish = close >= open;
            // DeepCharts institutional color scheme: Vibrant Green for Bullish, Vibrant Purple/Magenta for Bearish
            const spineColor = isBullish ? '#00e676' : '#d946ef';

            // 1. Left-Side Vertical Candle Spine & Wicks (DeepCharts style)
            const spineX = xLeft;
            const wickX = spineX + spineWidth / 2;

            ctx.strokeStyle = spineColor;
            ctx.lineWidth = 1.4;
            ctx.beginPath();
            ctx.moveTo(wickX, yHigh);
            ctx.lineTo(wickX, yLow);
            ctx.stroke();

            const spineTop = Math.min(yOpen, yClose);
            const spineH = Math.max(3, Math.abs(yClose - yOpen));
            ctx.fillStyle = spineColor;
            ctx.fillRect(spineX, spineTop, spineWidth, spineH);

            // 2. Footprint Cluster Area (to the right of the spine)
            const clusterLeft = spineX + spineWidth + 4;
            const clusterWidth = xRight - clusterLeft;
            const xMid = clusterLeft + clusterWidth / 2;
            const halfWidth = clusterWidth / 2;

            // Retrieve / Ensure Footprint profile
            const fp = this._ensureBarFootprint(bar);
            const rungKeys = Object.keys(fp);
            if (rungKeys.length === 0) continue;

            // Find POC (Point of Control = single row with highest total volume)
            let pocKey = null;
            let maxTotalVol = 1;
            let maxSingleSideVol = 1;

            rungKeys.forEach(k => {
                const item = fp[k];
                const bid = item.bid || 0;
                const ask = item.ask || 0;
                const tot = bid + ask;
                if (tot > maxTotalVol) {
                    maxTotalVol = tot;
                    pocKey = k;
                }
                if (bid > maxSingleSideVol) maxSingleSideVol = bid;
                if (ask > maxSingleSideVol) maxSingleSideVol = ask;
            });

            const rungStep = this._getFootprintRungStep(low, high);

            // 3. Draw Each Horizontal Price Rung (Bid x Ask & Dual Histogram Bars)
            rungKeys.forEach(k => {
                const price = parseFloat(k);
                const item = fp[k];
                const bid = Math.round(item.bid || 0);
                const ask = Math.round(item.ask || 0);

                const yTop = this.priceToY(price + rungStep / 2);
                const yBottom = this.priceToY(price - rungStep / 2);
                const rungH = Math.max(13, Math.abs(yBottom - yTop));
                const yRung = Math.min(yTop, yBottom);

                // Skip rungs outside candle wick boundary
                if (yRung + rungH < yHigh - 3 || yRung > yLow + 3) return;

                // Horizontal Histogram Bar Widths extending from center line
                const bidBarW = Math.max(0, Math.min(halfWidth - 3, (bid / maxSingleSideVol) * (halfWidth - 3)));
                const askBarW = Math.max(0, Math.min(halfWidth - 3, (ask / maxSingleSideVol) * (halfWidth - 3)));

                // Background Bar: Bid (extends leftwards from center)
                ctx.fillStyle = isBullish ? 'rgba(0, 230, 118, 0.20)' : 'rgba(217, 70, 239, 0.20)';
                ctx.fillRect(xMid - bidBarW, yRung + 1, bidBarW, rungH - 2);

                // Background Bar: Ask (extends rightwards from center)
                ctx.fillStyle = isBullish ? 'rgba(0, 230, 118, 0.30)' : 'rgba(217, 70, 239, 0.30)';
                ctx.fillRect(xMid, yRung + 1, askBarW, rungH - 2);

                // Subtle center vertical divider line
                ctx.fillStyle = 'rgba(255, 255, 255, 0.08)';
                ctx.fillRect(xMid - 0.5, yRung + 1, 1, rungH - 2);

                // Point of Control (POC) Highlight: Single row outlined in crisp Gold
                if (k === pocKey) {
                    ctx.strokeStyle = '#eab308'; // DeepCharts Gold
                    ctx.lineWidth = 1.5;
                    ctx.strokeRect(clusterLeft - 1, yRung, clusterWidth + 2, rungH);
                }

                // Volume Typography & Imbalance Highlighting
                const fmt = n => (n >= 1000 ? (n / 1000).toFixed(1) + 'K' : String(n));
                const bidStr = fmt(bid);
                const askStr = fmt(ask);

                const fontSize = Math.min(10, Math.max(8, Math.floor(rungH - 4)));
                ctx.font = `600 ${fontSize}px var(--font-mono, monospace)`;
                ctx.textBaseline = 'middle';
                const textY = yRung + rungH / 2;

                // Imbalance logic (DeepCharts: Cyan for buy imbalance, Magenta for sell imbalance)
                const isBuyImbalance = (ask >= bid * 2.8) && ask > 15;
                const isSellImbalance = (bid >= ask * 2.8) && bid > 15;

                // Bid Volume (Left half: aligned right towards center)
                ctx.textAlign = 'right';
                ctx.fillStyle = isSellImbalance ? '#ec4899' : '#cbd5e1';
                ctx.fillText(bidStr, xMid - 4, textY);

                // Ask Volume (Right half: aligned left away from center)
                ctx.textAlign = 'left';
                ctx.fillStyle = isBuyImbalance ? '#00e5ff' : '#cbd5e1';
                ctx.fillText(askStr, xMid + 4, textY);
            });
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

        ctx.restore();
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

        const firstLinePrice = Math.ceil(minPrice / step) * step;
        for (let p = firstLinePrice; p <= maxPrice; p += step) {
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

        // Active price: horizontal line + flush right price pill with live candle countdown.
        if (this.bars.length > 0) {
            const curBarIdx = (this.replayActive && this.replayIndex !== null)
                ? Math.min(this.replayIndex, this.bars.length - 1)
                : this.bars.length - 1;
            const activeBar = this.bars[curBarIdx];
            const lastClose = activeBar ? Number(activeBar.close) : 0;
            const yClose = this.priceToY(lastClose);
            if (isFinite(yClose) && yClose > 0 && yClose < this.mainPlotHeight) {
                const isBull = activeBar && activeBar.close >= activeBar.open;
                const pillColor = isBull ? '#10b981' : '#f43f5e';

                this.ctx.strokeStyle = isBull ? 'rgba(16, 185, 129, 0.55)' : 'rgba(244, 63, 94, 0.55)';
                this.ctx.lineWidth = 1.0;
                this.ctx.beginPath();
                this.ctx.moveTo(0, yClose);
                this.ctx.lineTo(this.plotWidth, yClose);
                this.ctx.stroke();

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
                    this.ctx.roundRect(pillX, pillY, pillW, pillH, [3, 0, 0, 3]);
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
        if (this.bars.length === 0) return;
        const curBarIdx = (this.replayActive && this.replayIndex !== null)
            ? Math.min(this.replayIndex, this.bars.length - 1)
            : this.bars.length - 1;
        const lastBar = this.bars[curBarIdx];
        if (!lastBar) return;
        const digits = this.priceDigits();
        const isBullish = lastBar.close >= lastBar.open;
        const color = isBullish ? '#089981' : '#f23645';

        this.ctx.textAlign = 'left';
        this.ctx.font = '12px Inter, sans-serif';
        this.ctx.fillStyle = '#e2e8f0';
        this.ctx.fillText(`${this.symbol} · ${this.timeframe} · Core Engine v2`, 15, 20);

        const ohlcText = `O ${Number(lastBar.open).toFixed(digits)}  H ${Number(lastBar.high).toFixed(digits)}  L ${Number(lastBar.low).toFixed(digits)}  C ${Number(lastBar.close).toFixed(digits)}  `;
        this.ctx.font = '11px monospace';
        this.ctx.fillStyle = '#94a3b8';
        this.ctx.fillText(ohlcText, 15, 38);

        const textOffset = this.ctx.measureText(ohlcText).width;
        const change = lastBar.close - lastBar.open;
        const pct = lastBar.open ? (change / lastBar.open) * 100 : 0;
        this.ctx.fillStyle = color;
        this.ctx.fillText(`${change >= 0 ? '+' : ''}${change.toFixed(digits)} (${pct.toFixed(2)}%)`, 15 + textOffset, 38);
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
