# Drawing Engine Message Sequences

This document outlines the visual interaction message sequences and control flows inside the modular Drawing Engine subsystem.

---

## 1. Create Drawing Sequence
When the user clicks a toolbar button and clicks/drags on the chart workspace:

```mermaid
sequenceDiagram
    actor User
    participant InteractionController
    participant DrawingManager
    participant SnappingEngine
    participant Plugin
    participant CommandStack
    participant RenderManager

    User->>InteractionController: Mouse Down (Tool Active)
    InteractionController->>DrawingManager: createDrawing(toolType)
    DrawingManager->>SnappingEngine: snap(barIndex, price)
    SnappingEngine-->>DrawingManager: snappedCoords
    DrawingManager->>Plugin: initialize(snappedCoords)
    InteractionController->>InteractionController: set interactionState = 'Drawing'
    
    User->>InteractionController: Mouse Drag
    InteractionController->>Plugin: update endBar, endPrice (snapped)
    
    User->>InteractionController: Mouse Up
    InteractionController->>CommandStack: execute(AddDrawingCommand)
    CommandStack->>DrawingManager: push to drawings list
    InteractionController->>InteractionController: set interactionState = 'Idle'
    InteractionController->>RenderManager: trigger redraw (requestAnimationFrame)
```

---

## 2. Move Drawing Sequence
When the user drags an existing drawing to relocate it:

```mermaid
sequenceDiagram
    actor User
    participant InteractionController
    participant DrawingManager
    participant HitTestEngine
    participant Plugin
    participant CommandStack
    participant RenderManager

    User->>InteractionController: Mouse Down
    InteractionController->>DrawingManager: Query drawings list
    DrawingManager->>HitTestEngine: hitTest(mouseX, mouseY)
    HitTestEngine-->>DrawingManager: clickedDrawing = True
    DrawingManager->>InteractionController: select(drawing)
    InteractionController->>InteractionController: set interactionState = 'MovingDrawing'
    
    User->>InteractionController: Mouse Drag
    InteractionController->>Plugin: Calculate delta & temporary translate anchors
    
    User->>InteractionController: Mouse Up
    InteractionController->>CommandStack: execute(MoveDrawingCommand)
    CommandStack->>Plugin: move(deltaBar, deltaPrice) permanently
    InteractionController->>InteractionController: set interactionState = 'Idle'
    InteractionController->>RenderManager: trigger redraw
```

---

## 3. Undo Execution Sequence
When the user triggers `Ctrl+Z` to reverse the last modification:

```mermaid
sequenceDiagram
    actor User
    participant KeyboardListener
    participant CommandStack
    participant Command
    participant DrawingManager
    participant RenderManager

    User->>KeyboardListener: Ctrl+Z Keydown
    KeyboardListener->>CommandStack: undo()
    CommandStack->>Command: undo()
    Command->>DrawingManager: remove from list / reverse delta shifts
    CommandStack->>CommandStack: push to redoStack
    KeyboardListener->>RenderManager: trigger redraw
```
