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
            color: '#2962ff',
            width: 2,
            lineStyle: 'solid', 
            opacity: 1.0,
            font: '12px monospace',
            fillColor: 'rgba(41, 98, 255, 0.1)'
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
            style: { ...this.style }
        };
    }

    deserialize(data) {
        this.id = data.id || this.id;
        this.inputs = { ...this.inputs, ...data.inputs };
        this.style = { ...this.style, ...data.style };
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
        this.style.color = '#eab308';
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
        this.style.color = '#a855f7';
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
        this.style.color = '#3b82f6';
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
            'macd': MACDPlugin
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
            rightAxisWidth: 70,
            bottomAxisHeight: 25,
            futureMargin: 15
        };

        this.symbol = 'EURUSD';
        this.timeframe = '1m';
        this.bars = [];

        // Subsystems Setup
        this.drawings = new DrawingManager();
        this.indicators = new IndicatorManager();
        this.activeDrawingTool = 'cursor'; 
        
        // Default indicator configurations
        this.indicators.addIndicator('sma', { period: 9, source: 'close' });
        this.indicators.addIndicator('rsi', { period: 14, source: 'close' });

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
            const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
            const host = window.location.hostname || 'localhost';
            const wsUrl = `${protocol}//${host}:8000/ws/ticks`;
            const socket = new WebSocket(wsUrl);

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
                setTimeout(() => this.initBclWebSocket(), 3000);
            };
        } catch (e) {
            console.warn('Bcl WebSocket init failed:', e);
        }
    }

    handleBclTick(tick) {
        if (!tick || !this.bars || this.bars.length === 0) return;
        if (tick.symbol && tick.symbol.toUpperCase() !== this.symbol.toUpperCase()) return;

        const price = Number(tick.price || tick.bid);
        if (isNaN(price) || price <= 0) return;

        const lastBar = this.bars[this.bars.length - 1];
        lastBar.close = price;
        lastBar.high = Math.max(lastBar.high, price);
        lastBar.low = Math.min(lastBar.low, price);
        lastBar.volume = (lastBar.volume || 0) + Number(tick.size || 1);

        const priceTag = document.getElementById('header-last-price');
        if (priceTag) priceTag.textContent = price.toFixed(price < 10 ? 5 : 2);

        this.render();
    }

    get subpanes() {
        return this.indicators.indicators.filter(i => i.style.pane === 'subpane');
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

    // Coordinate Transformation Engine
    barToX(barIndex) {
        const centerX = this.plotWidth / 2.0;
        return centerX + (barIndex - this.viewport.centerBarIndex) * this.viewport.pixelsPerBar;
    }

    xToBar(x) {
        const centerX = this.plotWidth / 2.0;
        return this.viewport.centerBarIndex + (x - centerX) / this.viewport.pixelsPerBar;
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

    getTimeframeMs() {
        switch (this.timeframe) {
            case '1m': return 60000;
            case '5m': return 300000;
            case '15m': return 900000;
            case '1h': return 3600000;
            case '4h': return 14400000;
            case '1d': return 86400000;
            default: return 60000;
        }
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

        this.bars.forEach(bar => {
            const h = Number(bar.high);
            const l = Number(bar.low);
            if (!isNaN(h)) maxPrice = Math.max(maxPrice, h);
            if (!isNaN(l)) minPrice = Math.min(minPrice, l);
        });

        if (!isFinite(minPrice) || !isFinite(maxPrice) || minPrice >= maxPrice) {
            minPrice = 1.0800;
            maxPrice = 1.0900;
        }

        const priceRange = (maxPrice - minPrice) || 0.0020;
        const padding = priceRange * 0.15;
        const adjustedMin = minPrice - padding;
        const adjustedMax = maxPrice + padding;

        const plotW = Math.max(100, this.plotWidth);
        const plotH = Math.max(100, this.mainPlotHeight);

        this.viewport.pixelsPerBar = Math.max(4.0, Math.min(100.0, plotW / 45.0));
        this.viewport.centerBarIndex = this.bars.length - 1 - (plotW / 2.0) / this.viewport.pixelsPerBar + this.viewport.futureMargin;
        this.viewport.centerPrice = (adjustedMin + adjustedMax) / 2.0;
        this.viewport.pixelsPerPrice = plotH / (adjustedMax - adjustedMin);
        this.viewport.autoScale = true;

        this.indicators.calculateAll(this.bars);
    }

    setInstrument(symbol) {
        this.symbol = symbol;
        this.bars = [];
        this.fetchHistoricalData();
    }

    setTimeframe(tf) {
        this.timeframe = tf;
        this.fetchHistoricalData();
    }

    setChartType(type) {}

    addTick(price, bidVol, askVol, size, side) {
        if (this.bars.length === 0) return;
        const lastBar = this.bars[this.bars.length - 1];

        lastBar.high = Math.max(lastBar.high, price);
        lastBar.low = Math.min(lastBar.low, price);
        lastBar.close = price;

        this.indicators.updateAll(this.bars.length - 1, this.bars);

        if (this.viewport.autoScale) {
            this.runAutoScale();
        }
    }

    fetchHistoricalData() {
        const symbol = this.symbol || 'EURUSD';
        const tf = this.timeframe || '1m';
        fetch(`http://localhost:8000/api/v1/history?symbol=${symbol}&timeframe=${tf}&outputsize=2000`)
            .then(res => res.json())
            .then(data => {
                if (data.status === 'success' && data.bars && data.bars.length > 0) {
                    this.bars = data.bars;
                    this.fitToScreen();
                } else {
                    this.generateSimulatedHistory();
                }
            })
            .catch(() => {
                this.generateSimulatedHistory();
            });
    }

    generateSimulatedHistory() {
        this.bars = [];
        let basePrice = 1.0850;
        const step = 0.0001;
        const now = Date.now();
        const count = 100;
        for (let i = 0; i < count; i++) {
            const barTime = new Date(now - (count - i) * 60000);
            const open = basePrice;
            const change = (Math.random() - 0.48) * 6 * step;
            const close = basePrice + change;
            const high = Math.max(open, close) + Math.random() * 3 * step;
            const low = Math.min(open, close) - Math.random() * 3 * step;
            const vol = Math.round(150 + Math.random() * 850);

            this.bars.push({
                timestamp: barTime.toISOString().replace('T', ' ').substring(0, 19),
                open, high, low, close, volume: vol,
                ticks: {}
            });
            basePrice = close;
        }
        this.fitToScreen();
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
                this.interactionState = 'Panning';
                this.startX = e.clientX;
                this.startY = e.clientY;
                this.startCenterBar = this.viewport.centerBarIndex;
                this.startCenterPrice = this.viewport.centerPrice;
                this.viewport.autoScale = false;
            }
        });

        this.canvas.addEventListener('mousemove', (e) => {
            const rect = this.canvas.getBoundingClientRect();
            const mouseX = e.clientX - rect.left;
            const mouseY = e.clientY - rect.top;

            this.crosshairX = mouseX;
            this.crosshairY = mouseY;

            const chartCoords = this.screenToChart(mouseX, mouseY);
            const snapped = this.drawings.snapping.snap(chartCoords.barIndex, chartCoords.price, this.bars);

            if (this.interactionState === 'Panning') {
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

            if (this.interactionState === 'Drawing' && this.drawings.selectedDrawing) {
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

        this.canvas.addEventListener('wheel', (e) => {
            e.preventDefault();
            const rect = this.canvas.getBoundingClientRect();
            const mouseX = e.clientX - rect.left;
            const mouseY = e.clientY - rect.top;

            if (mouseX > this.plotWidth) {
                const priceAnchor = this.yToPrice(mouseY);
                const zoomFactor = e.deltaY < 0 ? 1.1 : 0.9;
                this.viewport.pixelsPerPrice = Math.max(10.0, Math.min(this.viewport.pixelsPerPrice * zoomFactor, 1000000.0));
                this.viewport.centerPrice = priceAnchor - (this.mainPlotHeight / 2.0 - mouseY) / this.viewport.pixelsPerPrice;
                this.viewport.autoScale = false;
            } else {
                const barAnchor = this.xToBar(mouseX);
                const zoomFactor = e.deltaY < 0 ? 1.1 : 0.9;
                this.viewport.pixelsPerBar = Math.max(4.0, Math.min(this.viewport.pixelsPerBar * zoomFactor, 100.0));
                this.viewport.centerBarIndex = barAnchor - (mouseX - this.plotWidth / 2.0) / this.viewport.pixelsPerBar;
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
            this.fitToScreen();
        });
    }

    runAutoScale() {
        if (!this.bars || this.bars.length === 0) return;

        let minIdx = Math.floor(this.xToBar(0));
        let maxIdx = Math.ceil(this.xToBar(this.plotWidth));

        minIdx = Math.max(0, Math.min(this.bars.length - 1, minIdx));
        maxIdx = Math.max(0, Math.min(this.bars.length - 1, maxIdx));

        if (minIdx > maxIdx) {
            minIdx = 0;
            maxIdx = this.bars.length - 1;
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

        if (isFinite(minPrice) && isFinite(maxPrice) && maxPrice > minPrice) {
            const priceRange = maxPrice - minPrice || 0.0020;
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
        if (this.viewport.autoScale) {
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

        this.ctx.fillStyle = '#0a0d14';
        this.ctx.fillRect(0, 0, w, h);

        this.drawGrid();
        this.drawCandlesticks();
        
        // Render Overlay indicators (drawn on top of candles)
        this.drawOverlayIndicators();
        
        // Render Subpane indicators (Volume, RSI, MACD, etc. below candles)
        this.drawSubpaneIndicators();

        this.drawDrawings();
        this.drawCrosshairs();
        this.drawPriceAxis();
        this.drawTimeAxis();
        this.drawHUD();
    }

    drawGrid() {
        this.ctx.strokeStyle = 'rgba(255, 255, 255, 0.02)';
        this.ctx.lineWidth = 1.0;

        let indexInterval = 10;
        if (this.viewport.pixelsPerBar < 6) indexInterval = 50;
        else if (this.viewport.pixelsPerBar < 12) indexInterval = 20;
        else if (this.viewport.pixelsPerBar > 40) indexInterval = 5;

        const startIdx = Math.floor(this.xToBar(0));
        const endIdx = Math.ceil(this.xToBar(this.plotWidth));

        for (let idx = startIdx - (startIdx % indexInterval); idx <= endIdx; idx += indexInterval) {
            const x = this.barToX(idx);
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

        minIdx = Math.max(0, Math.min(this.bars.length - 1, minIdx));
        maxIdx = Math.max(0, Math.min(this.bars.length - 1, maxIdx));

        if (minIdx > maxIdx) {
            minIdx = 0;
            maxIdx = this.bars.length - 1;
        }

        for (let i = minIdx; i <= maxIdx; i++) {
            const bar = this.bars[i];
            if (!bar) continue;

            const open = Number(bar.open);
            const high = Number(bar.high);
            const low = Number(bar.low);
            const close = Number(bar.close);

            if (isNaN(open) || isNaN(high) || isNaN(low) || isNaN(close)) continue;

            const x = this.barToX(i);
            const w = Math.max(1, this.viewport.pixelsPerBar - 2);

            const yOpen = this.priceToY(open);
            const yClose = this.priceToY(close);
            const yHigh = this.priceToY(high);
            const yLow = this.priceToY(low);

            if (isNaN(x) || isNaN(yOpen) || isNaN(yClose) || isNaN(yHigh) || isNaN(yLow)) continue;

            const isBullish = close >= open;
            const color = isBullish ? '#089981' : '#f23645';

            this.ctx.strokeStyle = color;
            this.ctx.lineWidth = 1.2;
            this.ctx.beginPath();
            this.ctx.moveTo(x, yHigh);
            this.ctx.lineTo(x, yLow);
            this.ctx.stroke();

            const bodyHeight = Math.max(1, Math.abs(yClose - yOpen));
            this.ctx.fillStyle = color;
            this.ctx.fillRect(x - w / 2, Math.min(yOpen, yClose), w, bodyHeight);
        }
    }

    drawOverlayIndicators() {
        const overlays = this.indicators.indicators.filter(i => i.style.pane === 'overlay');
        const minIdx = Math.max(0, Math.floor(this.xToBar(0)));
        const maxIdx = Math.min(this.bars.length - 1, Math.ceil(this.xToBar(this.plotWidth)));

        overlays.forEach(ind => {
            const series = ind.outputs.value;
            if (!series) return;

            this.ctx.strokeStyle = ind.style.color;
            this.ctx.lineWidth = ind.style.width;
            this.ctx.beginPath();
            
            let first = true;
            for (let i = minIdx; i <= maxIdx; i++) {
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
        const maxIdx = Math.min(this.bars.length - 1, Math.ceil(this.xToBar(this.plotWidth)));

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

            const series = ind.outputs.value || ind.outputs.macd;
            if (series) {
                // Find min/max values in visible window to auto scale this subpane
                let minV = Infinity;
                let maxV = -Infinity;

                if (ind.type === 'rsi') {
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
                
                if (ind.type === 'rsi') {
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
                if (ind.type === 'macd') {
                    // MACD Line
                    this.ctx.strokeStyle = ind.style.color;
                    this.ctx.lineWidth = 1.2;
                    this.ctx.beginPath();
                    let first = true;
                    for (let i = minIdx; i <= maxIdx; i++) {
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
        if (this.crosshairX === 0 && this.crosshairY === 0) return;
        if (this.crosshairX > this.plotWidth || this.crosshairY > this.mainPlotHeight) return;

        const nearestBarIdx = Math.max(0, Math.min(this.bars.length - 1, Math.round(this.xToBar(this.crosshairX))));
        const snappedX = this.barToX(nearestBarIdx);
        const snappedY = this.crosshairY;

        this.ctx.strokeStyle = 'rgba(255, 255, 255, 0.20)';
        this.ctx.lineWidth = 1.0;
        this.ctx.setLineDash([4, 4]);

        this.ctx.beginPath();
        this.ctx.moveTo(snappedX, 0);
        this.ctx.lineTo(snappedX, this.mainPlotHeight + (this.subpanes.length * this.subpaneHeight));
        this.ctx.stroke();

        this.ctx.beginPath();
        this.ctx.moveTo(0, snappedY);
        this.ctx.lineTo(this.plotWidth, snappedY);
        this.ctx.stroke();

        this.ctx.setLineDash([]);

        const price = this.yToPrice(snappedY);
        const digits = this.symbol === 'USDJPY' ? 2 : 4;

        this.ctx.fillStyle = '#2563eb';
        this.ctx.fillRect(this.plotWidth, snappedY - 9, this.viewport.rightAxisWidth, 18);
        this.ctx.fillStyle = '#ffffff';
        this.ctx.font = '10px monospace';
        this.ctx.textAlign = 'left';
        this.ctx.textBaseline = 'middle';
        this.ctx.fillText(price.toFixed(digits), this.plotWidth + 5, snappedY);

        const bar = this.bars[nearestBarIdx];
        if (bar) {
            this.ctx.fillStyle = '#2563eb';
            const labelWidth = this.ctx.measureText(bar.timestamp).width;
            const fullTotalHeight = this.mainPlotHeight + (this.subpanes.length * this.subpaneHeight);
            this.ctx.fillRect(snappedX - labelWidth / 2 - 5, fullTotalHeight, labelWidth + 10, this.viewport.bottomAxisHeight);
            this.ctx.fillStyle = '#ffffff';
            this.ctx.textAlign = 'center';
            this.ctx.fillText(bar.timestamp, snappedX, fullTotalHeight + this.viewport.bottomAxisHeight / 2);
        }
    }

    drawPriceAxis() {
        const fullTotalHeight = this.mainPlotHeight + (this.subpanes.length * this.subpaneHeight);
        
        this.ctx.fillStyle = '#0e111a';
        this.ctx.fillRect(this.plotWidth, 0, this.viewport.rightAxisWidth, this.mainPlotHeight);

        this.ctx.strokeStyle = '#1e293b';
        this.ctx.lineWidth = 1.0;
        this.ctx.beginPath();
        this.ctx.moveTo(this.plotWidth, 0);
        this.ctx.lineTo(this.plotWidth, fullTotalHeight);
        this.ctx.stroke();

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

        const digits = this.symbol === 'USDJPY' ? 2 : 4;
        this.ctx.fillStyle = '#94a3b8';
        this.ctx.font = '10px monospace';
        this.ctx.textAlign = 'left';
        this.ctx.textBaseline = 'middle';

        const firstLinePrice = Math.ceil(minPrice / step) * step;
        for (let p = firstLinePrice; p <= maxPrice; p += step) {
            const y = this.priceToY(p);
            if (y > 0 && y < this.mainPlotHeight) {
                this.ctx.fillText(p.toFixed(digits), this.plotWidth + 5, y);
            }
        }

        if (this.bars.length > 0) {
            const lastClose = this.bars[this.bars.length - 1].close;
            const yClose = this.priceToY(lastClose);
            if (yClose > 0 && yClose < this.mainPlotHeight) {
                this.ctx.fillStyle = '#089981';
                this.ctx.fillRect(this.plotWidth, yClose - 9, this.viewport.rightAxisWidth, 18);
                this.ctx.fillStyle = '#ffffff';
                this.ctx.fillText(lastClose.toFixed(digits), this.plotWidth + 5, yClose);
            }
        }
    }

    drawTimeAxis() {
        const fullTotalHeight = this.mainPlotHeight + (this.subpanes.length * this.subpaneHeight);

        this.ctx.fillStyle = '#0e111a';
        this.ctx.fillRect(0, fullTotalHeight, this.viewport.chartWidth, this.viewport.bottomAxisHeight);

        this.ctx.strokeStyle = '#1e293b';
        this.ctx.lineWidth = 1.0;
        this.ctx.beginPath();
        this.ctx.moveTo(0, fullTotalHeight);
        this.ctx.lineTo(this.viewport.chartWidth, fullTotalHeight);
        this.ctx.stroke();

        this.ctx.fillStyle = '#94a3b8';
        this.ctx.font = '10px monospace';
        this.ctx.textAlign = 'center';
        this.ctx.textBaseline = 'middle';

        let indexInterval = 10;
        if (this.viewport.pixelsPerBar < 6) indexInterval = 50;
        else if (this.viewport.pixelsPerBar < 12) indexInterval = 20;
        else if (this.viewport.pixelsPerBar > 40) indexInterval = 5;

        const startIdx = Math.floor(this.xToBar(0));
        const endIdx = Math.ceil(this.xToBar(this.plotWidth));

        for (let idx = startIdx - (startIdx % indexInterval); idx <= endIdx; idx += indexInterval) {
            const x = this.barToX(idx);
            if (x > 0 && x < this.plotWidth) {
                const ts = this.barToTime(idx);
                const barDate = new Date(ts);
                let label = "";
                if (!isNaN(barDate.getTime())) {
                    const hrs = String(barDate.getHours()).padStart(2, '0');
                    const mins = String(barDate.getMinutes()).padStart(2, '0');
                    label = `${hrs}:${mins}`;
                } else {
                    label = String(idx);
                }
                this.ctx.fillText(label, x, fullTotalHeight + this.viewport.bottomAxisHeight / 2);
            }
        }
    }

    drawHUD() {
        if (this.bars.length === 0) return;
        const lastBar = this.bars[this.bars.length - 1];
        const digits = this.symbol === 'USDJPY' ? 2 : 4;
        const isBullish = lastBar.close >= lastBar.open;
        const color = isBullish ? '#089981' : '#f23645';

        this.ctx.textAlign = 'left';
        this.ctx.font = '12px Inter, sans-serif';
        this.ctx.fillStyle = '#e2e8f0';
        this.ctx.fillText(`${this.symbol} · ${this.timeframe} · Core Engine v2`, 15, 20);

        const ohlcText = `O ${lastBar.open.toFixed(digits)}  H ${lastBar.high.toFixed(digits)}  L ${lastBar.low.toFixed(digits)}  C ${lastBar.close.toFixed(digits)}  `;
        this.ctx.font = '11px monospace';
        this.ctx.fillStyle = '#94a3b8';
        this.ctx.fillText(ohlcText, 15, 38);

        const textOffset = this.ctx.measureText(ohlcText).width;
        const change = lastBar.close - lastBar.open;
        const pct = (change / lastBar.open) * 100;
        this.ctx.fillStyle = color;
        this.ctx.fillText(`${change >= 0 ? '+' : ''}${change.toFixed(digits)} (${pct.toFixed(2)}%)`, 15 + textOffset, 38);
    }
}

// Auto-initialize instance
(function initCanvasEngine() {
    function start() {
        if (!window.orderFlowChartInstance && document.getElementById('terminal-candlestick-chart')) {
            window.orderFlowChartInstance = new OrderFlowChart('terminal-candlestick-chart');
            console.log("Apex Core ChartEngine with Indicators initialized.");
        }
    }
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', start);
    } else {
        setTimeout(start, 50);
    }
})();
