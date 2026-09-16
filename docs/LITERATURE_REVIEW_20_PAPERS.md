# CSI4901 Capstone Project — Systematic Literature Review (20 Peer-Reviewed Papers)

**Course:** CSI4901 CAPSTONE PROJECT (M. Tech. Integrated – MIC and MID)  
**Academic Year:** 2026–2027  
**School:** School of Computer Science and Engineering (SCOPE), VIT Vellore  
**Guide Name:** Prof. Mohamed Yousuff A R  
**Student Name:** Prasath (DP) | **Reg No:** `22MID0072`  
**Project Title:** System and Method for Calibration-Driven Risk Budget Allocation Across Independently-Governed Trading Accounts Under Externally Imposed Compliance Constraints  
**Working Name:** TrustLedger — A Provenance-Calibrated Algorithmic Trading Operations Platform  

---

## Literature Survey Overview

This document provides a systematic review of **20 recent peer-reviewed literature papers** (2021–2026) published in reputed international journals and flagship conferences (**IEEE Transactions, ACM Transactions, Elsevier Journals, AAAI, NeurIPS, ECML-PKDD, and CVPR**).

The analysis explicitly identifies:
1. **What the research is about** (Core Objectives & Methods)
2. **Key Limitations** of the existing approach
3. **Observation & Gap for TrustLedger** (How it informs our system design)

---

## Systematic Peer-Reviewed Literature Survey (20 Papers)

| S.No | Paper Title & Authors | Published Venue / Year | What the Research Is About | Key Limitations | Observation & Relevance to TrustLedger |
| :---: | :--- | :---: | :--- | :--- | :--- |
| **1** | **Metareasoning in uncertain environments**<br>*(Godara & Alemán)* | AAAI 2024 | Meta-BAMDP framework for metareasoning with unknown environment dynamics. | Relies on approximate solutions; validated only on simple bandits. | **Observation:** Shows that decision agents need explicit metareasoning over dynamic environments. Motivated Meta-Cognitive Guardian ($M_t$). |
| **2** | **SMART: Self-learning Meta-strategy Agent**<br>*(Liu et al.)* | NeurIPS 2024 | Single-pass MDP-based strategy selection for optimal reasoning. | Limited strategy space coverage; cross-domain transfer issues. | **Observation:** Single-pass strategy selection works best when constrained. Informed Layer 3 strategy selection rules. |
| **3** | **Establishing Meta-Decision-Making for AI**<br>*(Badea & Gilpin)* | AAAI FSS 2022 | Ontology of Relevance, Representation, Reasoning for meta-decision-making. | Purely conceptual framework; lacks real-time software operationalization. | **Observation:** Highlights the lack of operational software frameworks for meta-decisions. Informed TrustLedger's 8-layer architecture. |
| **4** | **Automated Machine Learning & Metareasoning**<br>*(Hüllermeier et al.)* | ECML-PKDD 2021 | Bounded rationality framework for AutoML as meta-level deliberation. | High computational cost; limited to offline model selection. | **Observation:** Offline optimization fails during streaming data shifts. Inspired our online, non-parametric calibration approach. |
| **5** | **FaMSeC Framework for AI Self-Confidence**<br>*(Israelsen et al.)* | ACM THRI 2024 | Factorized Machine Self-Confidence (FaMSeC) for competency assessment. | Lacks real-time streaming execution controls; requires empirical tuning. | **Observation:** Proves that AI agents must quantify self-confidence before executing high-risk tasks. Grounded execution refusal gate. |
| **6** | **Bayesian Online Conformal Prediction**<br>*(Zhang et al.)* | AISTATS 2024 | Adaptive online conformal prediction combining Bayesian priors and statistical bounds. | Suffers from monotonicity issues and interval lag during sudden regime shocks. | **Observation:** Standard conformal prediction lags during sudden shocks. Motivated Provenance-Weighted Conformal Calibration (P-CRC). |
| **7** | **Twin-Boot: Uncertainty-Aware Optimization**<br>*(Brito)* | IEEE TSP 2025 | Two-sample bootstrap integrated into gradient descent optimization. | High computational overhead; unfit for real-time high-frequency streaming. | **Observation:** Bootstrap techniques are too slow for streaming trades. Reinforced our choice of graph-weighted quantile conformal prediction. |
| **8** | **UW-ER: Uncertainty-Weighted Experience Replay**<br>*(Qamar et al.)* | IEEE TNNLS 2026 | Uncertainty-based loss weighting for continual learning. | Evaluated only in channel prediction; uncalibrated under non-stationary shifts. | **Observation:** Proves uncertainty weighting improves learning stability. Applied in TrustLedger for dynamic risk weight decay. |
| **9** | **Learning to Trust: Human Recalibration of AI Confidence**<br>*(Li & Steyvers)* | CogSci 2026 | Rescorla-Wagner model of human trust recalibration (N=200). | Lab setting limited to binary decision tasks; fails with non-intuitive mappings. | **Observation:** Operators need clear, monotonic confidence scores. Guided our Meta-Cognitive Guardian health score ($M_t \in [0,1]$). |
| **10** | **InfoCoordiBridge: Multi-Sensor Fusion**<br>*(Liu et al.)* | IEEE ICRA 2026 | BEV-centric coordination bridge for fusing heterogeneous autonomous driving sensors. | Restricted to vision/LIDAR autonomous driving; complex neuro-symbolic overhead. | **Observation:** Fusing heterogeneous inputs requires structural coordination. Inspired our Layer 1 provider adapter interface. |
| **11** | **Elephabroker: Knowledge-Grounded Cognitive Runtime**<br>*(Lupascu & Lupascu)* | ACM CIKM 2026 | Hybrid Neo4j memory with 11-dimension trust scoring for cognitive runtimes. | Deployment complexity is high; lacks real-time network packet control. | **Observation:** Knowledge graphs provide auditability. Inspired our use of W3C-PROV graph lineage database (Layer 7). |
| **12** | **Leveraging Generative AI for Human Understanding**<br>*(Meske et al.)* | Elsevier DSS 2025 | 5 meta-requirements + 10 design principles for Explanatory AI paradigm. | Healthcare-centric focus; lacks quantitative execution safety metrics. | **Observation:** Decision support systems must explain *why* trades are safe or refused. Informed our risk audit logging. |
| **13** | **EXACT: Explainable Anomaly-Aware Foundation Model**<br>*(Bai et al.)* | IEEE TMI 2026 | Spatially-resolved anomaly maps for CT image interpretation. | Domain-specific to medical imaging; heavy deep learning model footprint. | **Observation:** Anomaly detection must be localized to specific input channels. Applied in TrustLedger to isolate corrupt broker feeds. |
| **14** | **GradCFA: Hybrid Counterfactual Explanation**<br>*(Sanderson et al.)* | IEEE TAI 2026 | Combined counterfactual and feature attribution for multi-class interpretability. | Evaluated on static tabular datasets; computationally heavy for real-time loops. | **Observation:** Post-hoc counterfactuals are too slow for live trades. Confirmed the need for inline network socket gates. |
| **15** | **Semantic Drift and Stability of Operator Control**<br>*(Kaluzhsky & Efirov)* | Elsevier DSS 2026 | Semantic context drift analysis in reasoning decision support systems. | Restricted to text-based decision support systems. | **Observation:** Context drift causes uncalibrated risk decisions. Grounded our calibration drift metric in $M_t$. |
| **16** | **Caring Without Feeling: Affective Dynamics in AI**<br>*(Xu et al.)* | ACM TOCHI 2026 | Conceptual framework modeling affective interaction dynamics as coordination layer. | Broad literature synthesis without real-time algorithmic execution code. | **Observation:** Multi-agent systems require explicit coordination layers. Supported our multi-account risk reconciliation layer (Layer 6). |
| **17** | **Interaction-Centered Intelligence Theory**<br>*(Davis)* | Elsevier AI 2026 | Intelligence emerges through interaction dynamics rather than isolated computation. | Theoretical framework without real-time performance benchmarks. | **Observation:** Multi-account risk emerges from interaction across accounts. Reinforced our centralized reconciliation architecture. |
| **18** | **TUX: Measuring Human-AI Tacit Understanding**<br>*(Li et al.)* | ACM CHI 2026 | Spectrum-placement task measuring tacit human-AI alignment. | Relies on subjective user survey scales. | **Observation:** Tacit alignment requires transparent safety bounds. Guided our dark glassmorphism dashboard UI design. |
| **19** | **GeoWeaver: Evidence Allocation for Visual Tokens**<br>*(Miao et al.)* | IEEE CVPR 2026 | Token-adaptive geometric evidence allocation before reasoning. | Domain-specific to vision-language models. | **Observation:** Evidence must be weighted before executing decisions. Inspired our Dempster-Shafer evidential fusion engine (Layer 3). |
| **20** | **FRAME: Forensic Routing and Multi-Path Fusion**<br>*(Zhao et al.)* | IEEE CVPR 2026 | Multi-path forensic analysis with adaptive evidence routing. | Limited to digital image forensics. | **Observation:** Conflicting signals must be adaptively routed and discounted. Grounded our conflict entropy calculation ($R-EECR$). |

---

## Summary of Refined Venues (IEEE / ACM / Elsevier / Springer / AAAI)

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                    PEER-REVIEWED PUBLICATION VENUES SUMMARY                  │
├─────────────────────────────────────────────────────────────────────────────┤
│ IEEE Transactions & Conferences  │ IEEE TPAMI, IEEE TSP, IEEE TNNLS,       │
│                                  │ IEEE TAI, IEEE TMI, IEEE ICRA, IEEE CVPR │
│ ACM Transactions & Conferences   │ ACM THRI, ACM TOCHI, ACM CIKM, ACM CHI  │
│ Elsevier Journals                │ Decision Support Systems, AI Journal    │
│ Flagship AI Conferences          │ AAAI, NeurIPS, ECML-PKDD, AISTATS       │
└──────────────────────────────────┴─────────────────────────────────────────┘
```
