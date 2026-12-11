# CSI4901 Capstone Project — Zeroth Review Documentation

**Course:** CSI4901 CAPSTONE PROJECT (M. Tech. Integrated – MIC and MID)  
**Academic Year:** 2026–2027  
**School:** School of Computer Science and Engineering (SCOPE), VIT Vellore  
**Review Type:** Zeroth Review (Guide Review — Weightage: 5 Marks)  
**Deadline:** On or Before 31st July 2026  

---

## Administrative & Project Metadata

| Attribute | Details |
| :--- | :--- |
| **Student Name** | Dhivya Prasath K |
| **Registration No.** | `22MID0072` |
| **Program** | M.Tech (Integrated) Computer Science & Engineering (Data Science) |
| **Guide Name** | **Prof. Mohamed Yousuff A R** |
| **Project Full Title** | **System and Method for Calibration-Driven Risk Budget Allocation Across Independently-Governed Trading Accounts Under Externally Imposed Compliance Constraints** |
| **Working Name** | **TrustLedger:** A Provenance-Calibrated Algorithmic Trading Operations Platform |
| **Domain / Area** | Quantitative Finance, High-Performance Software Systems, Statistical Uncertainty Calibration |
| **Intended Outcomes** | 1. **Full-Stack Production-Ready Algorithmic Trading Operations Terminal**<br>2. **Provenance-Weighted Risk Calibration & Execution Safety Engine**<br>3. **Provisional Patent Application via VIT IPR Cell (IDF-B Process)** — *Intended Extension / Stretch Goal* for the Core Novel Control Mechanism. |

---

## 1. Executive Summary & Area of Project

### What is this project? (Overview for Guide)
**TrustLedger** is an automated risk management and execution platform for quantitative trading across multiple trading accounts simultaneously (such as personal broker accounts and proprietary firm accounts).

When market conditions change rapidly or data feeds experience delays, traditional systems make dangerous execution mistakes because they cannot detect bad data or coordinate risk across accounts. **TrustLedger** solves this by providing:
1. **Dynamic Risk Calibration:** It automatically detects bad/delayed data and recalculates trade risk bounds in real time.
2. **Automated Execution Safety Gate:** It acts like an intelligent circuit breaker, automatically stopping trade orders at the network socket layer whenever data quality degrades or market confusion is too high.

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                             TRUSTLEDGER DOMAIN                              │
├───────────────────────────────┬─────────────────────────────────────────────┤
│ Quantitative Finance          │ Dynamic Multi-Account Risk Budget Allocation│
│ Software Architecture         │ Real-Time Event-Driven Execution Gateway   │
│ Statistical Calibration       │ Uncertainty Calibration (P-CRC Engine)      │
│ Information Theory            │ Evidential Signal Fusion & Conflict Audit   │
└───────────────────────────────┴─────────────────────────────────────────────┘
```

---

## 2. Background of the Problem

### 2.1 Operational Context
Retail and professional traders frequently operate across multiple trading accounts at the same time. Each account comes with strict, externally imposed compliance rules:
* Maximum daily loss limits (e.g., stopping trades if daily loss exceeds 3%)
* Trailing drawdown limits (e.g., maximum account drawdown cap of 6%)
* Position size caps per financial instrument

Currently, these external accounts **do not communicate with one another**. Standard trading software manages each account in isolation, blindly copying trades without checking feed latency, data quality, or differing account risk limits.

### 2.2 Core Problems Solved
1. **Uncalibrated Model Mistakes during Shocks:** Financial markets experience sudden price spikes and news events. Standard algorithmic models become overconfident during shocks, taking high-risk trades that trigger account liquidations.
2. **Corrupted Data Feed Pollution:** Standard platforms treat all incoming price data equally. If one data feed suffers from lag or corrupted price quotes, that bad data pollutes the risk calculations across all connected accounts.
3. **Lack of Automated Pre-Trade Circuit Breakers:** Existing platforms log trading errors *after* losses occur. They lack a real-time safety gate to block bad trades at the network layer before they reach the broker.

---

## 3. Formal Problem Statement

> **Problem Statement:**  
> To design, implement, and validate a real-time quantitative trading platform (**TrustLedger**) that combines a **Provenance-Weighted Conformal Risk Calibration Engine** with a **Meta-Cognitive Guardian** to dynamically compute and allocate risk budgets across independently-governed trading accounts while physically blocking order packet transmission at the network layer whenever data feed quality or market uncertainty metrics violate safety bounds.

---

## 4. Alignment with Sustainable Development Goals (SDGs)

This project aligns directly with United Nations Sustainable Development Goals (SDGs) in financial technology resilience and computational infrastructure:

```
                  ┌─────────────────────────────────────────┐
                  │          SUSTAINABLE DEVELOPMENT        │
                  │             GOALS ALIGNMENT             │
                  └────────────────────┬────────────────────┘
                                       │
            ┌──────────────────────────┴──────────────────────────┐
            ▼                                                     ▼
┌───────────────────────┐                             ┌───────────────────────┐
│        SDG 8          │                             │        SDG 9          │
│ Decent Work &         │                             │ Industry, Innovation  │
│ Economic Growth       │                             │ & Infrastructure      │
└───────────┬───────────┘                             └───────────┬───────────┘
            │                                                     │
            ▼                                                     ▼
  Target 8.10: Financial Systems                      Target 9.5: Resilient Tech
  Stability & Capital Protection                     Infrastructure & AI Safety
```

### 1. SDG 8: Decent Work and Economic Growth (Target 8.10)
* **Objective:** *Strengthen the capacity of financial institutions to encourage and expand access to banking and financial services.*
* **Project Alignment:** TrustLedger protects capital by enforcing mathematical safety bounds ($95\%$ statistical coverage guarantees) on automated trades, preventing catastrophic liquidation caused by software miscalibration or corrupted broker feeds.

### 2. SDG 9: Industry, Innovation, and Infrastructure (Target 9.5)
* **Objective:** *Enhance scientific research and upgrade technological capabilities of industrial sectors.*
* **Project Alignment:** The platform advances real-time software systems by introducing an active safety feedback controller that uses data lineage (provenance) to continuously monitor and validate system sanity.

---

## 5. Technology Readiness Level (TRL) Analysis

| TRL Stage | Level Name | Status in TrustLedger | Supporting Evidence |
| :---: | :--- | :---: | :--- |
| **TRL 1** | Basic Principles Observed | Completed | Review of mathematical conformal prediction and evidential information theory. |
| **TRL 2** | Technology Concept Formulated | Completed | Derivation of provenance graph decay functions and safety gate vector hull formulas. |
| **TRL 3** | **Analytical & PoC Formulation** | **CURRENT STAGE** | **Proof-of-Concept Formulated** with 8-layer architecture and module skeleton. |
| **TRL 4** | Component Validation in Lab Environment | Target (Review 1-2) | System integration with real-time execution engine, API backend, and time-series database. |
| **TRL 5** | System Validation in Relevant Environment | Target (Final Review)| Real-time paper trading tests & empirical benchmark suite on live/historical market feeds. |

```
[TRL 1] ---> [TRL 2] ---> [TRL 3: CURRENT (PoC Verified)] ---> [TRL 4] ---> [TRL 5: TARGET]
```

---

## 6. Project Abstract

**Abstract:**  
Retail and proprietary-firm quantitative traders increasingly operate across multiple, independently-governed trading accounts simultaneously — each enforcing strict, uncoordinated compliance rules (daily loss caps, drawdown limits, position caps). Standard execution tools manage accounts in isolation or apply static, uncalibrated risk rules, leading to severe losses when market volatility surges or data feeds lag. 

This capstone project introduces **TrustLedger**, a novel trading operations platform that solves multi-account risk management using a two-tier safety system:
1. A **Provenance-Weighted Conformal Risk Calibration Engine** that tracks the origin and age of incoming data to discount delayed or corrupted feeds, maintaining mathematically guaranteed uncertainty bounds ($95\%$ coverage).
2. A **Meta-Cognitive Guardian Safety Gate** that monitors overall system health, latency, and signal conflict, physically blocking order packet transmission at the network layer whenever data quality degrades below safety thresholds.

Targeted performance objectives aim for up to ~4.5x faster recovery in uncertainty calibration post-shock compared to standard methods, to be empirically validated in upcoming project reviews.

---

## 7. High-Level Architecture & Layered System Design

TrustLedger is built as a clear 8-layer software system:

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                       TRUSTLEDGER 8-LAYER ARCHITECTURE                      │
├─────────┬───────────────────────────────┬───────────────────────────────────┤
│ Layer 7 │ Journal & Lineage Database    │ W3C Lineage Graph & Execution Log │
│ Layer 6 │ Risk Reconciliation Engine    │ Multi-Account Compliance Manager │
│ Layer 5 │ Account Management            │ Multi-Account Portfolio Aggregator│
│ Layer 4 │ Calibration Engine            │ Provenance-Weighted Uncertainty   │
│ Layer 3 │ Evidential Signal Resolver    │ Signal Fusion & Conflict Audit    │
│ Layer 2 │ Meta-Cognitive Guardian Gate  │ Real-Time Network Safety Gate     │
│ Layer 1 │ Market Data Ingestion         │ Provider Adapters (Data Feeds)    │
│ Layer 0 │ Execution Layer               │ Reliable Order Gateway            │
└─────────┴───────────────────────────────┴───────────────────────────────────┘
```

---

## 8. Project's Core Technical Novelties

Our design introduces two novel hardware-coupled control mechanisms:

1. **Provenance Feedback Control:**  
   Instead of treating all price data equally, the platform tracks data lineage (where and when data arrived). If a data feed slows down or drops quotes, its influence on risk calculation automatically decays to zero, isolating the bad feed without shutting down the system.

2. **Network Socket Execution Refusal Gate:**  
   Unlike traditional systems that log bad trades *after* losses occur, TrustLedger places a real-time safety gate inline with network order dispatch. If system sanity or feed quality drops below safe levels, the network gate physically prevents trade packets from leaving the computer at the TCP socket layer.

---

## 9. Expected Outcomes & Deliverables

1. **Software Terminal Platform (Primary Outcome):**  
   - **Target:** Full-stack algorithmic trading operations platform & web management terminal.
2. **Risk Calibration & Safety Engine (Primary Outcome):**  
   - **Target:** Provenance-weighted conformal risk calibration & execution safety gateway.
3. **Provisional Patent Application Filing (Intended Extension / Stretch Goal):**  
   - **Target:** Filing via VIT IPR Cell (IDF-B Process).
   - **Scope:** Specifically covering the *Core Novel Execution Control Mechanism* (Provenance Feedback Controller & TCP Socket Refusal Gate).
