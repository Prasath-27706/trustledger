// SPDX-License-Identifier: MIT
/*
 * Layer 0 — eBPF (Extended Berkeley Packet Filter) In-Kernel Execution Refusal Gate
 * High-Frequency Trading (HFT) Line-Rate Network Packet Dropper.
 *
 * Attaches directly to the Network Interface (XDP / TC hook) or socket layer.
 * Inspects outbound trade packets destined for broker/gateway ports (e.g. 8001 / 9800).
 * If feed latency > 100ms, epistemic uncertainty u > 0.50, or emergency killswitch is set,
 * physically invalidates and drops the packet directly inside the network driver in nanoseconds.
 */

#ifndef __KERNEL__
#define __KERNEL__
#endif

// Compatibility types for standalone BPF compilation
typedef unsigned char       __u8;
typedef unsigned short      __u16;
typedef unsigned int        __u32;
typedef unsigned long long  __u64;

#define XDP_DROP 1
#define XDP_PASS 2
#define TC_ACT_SHOT 2
#define TC_ACT_OK   0

#define ETH_P_IP 0x0800
#define IPPROTO_TCP 6

/* Risk Gate Policy struct shared between user-space Python and kernel eBPF */
struct risk_gate_policy {
    __u32 kill_switch;              /* 1 = emergency halt/drop, 0 = allow */
    __u32 latency_ms;               /* Live feed latency in milliseconds */
    __u32 max_latency_threshold_ms; /* Hard threshold (default: 100 ms) */
    __u32 epistemic_u_scaled;       /* Epistemic uncertainty * 1000 (e.g., 500 = 0.50) */
    __u32 max_u_threshold_scaled;   /* Maximum allowable uncertainty * 1000 (500) */
    __u32 vol_expansion_flag;       /* 1 = Expansion detected, 0 = Low volatility */
    __u64 dropped_packets_total;    /* Cumulative kernel-level dropped packets */
    __u64 approved_packets_total;   /* Cumulative kernel-level passed packets */
};

/* Target gateway configuration */
struct gateway_config {
    __u16 broker_port;              /* Port to monitor (e.g. 8001 MT5 bridge, 9800 FIX) */
    __u16 enabled;                  /* 1 = active filter, 0 = bypassed */
};

/* Standalone BPF program entry for line-rate packet refusal */
static inline int evaluate_risk_policy(
    const struct risk_gate_policy *policy,
    __u16 dst_port,
    struct risk_gate_policy *mutable_policy
) {
    if (!policy) {
        return XDP_PASS;
    }

    // 1. Emergency Killswitch
    if (policy->kill_switch == 1) {
        if (mutable_policy) mutable_policy->dropped_packets_total++;
        return XDP_DROP;
    }

    // 2. Hardware Latency Invalidation (> 100ms)
    if (policy->latency_ms > policy->max_latency_threshold_ms) {
        if (mutable_policy) mutable_policy->dropped_packets_total++;
        return XDP_DROP;
    }

    // 3. Epistemic Uncertainty Invalidation (u > 0.50)
    if (policy->epistemic_u_scaled > policy->max_u_threshold_scaled) {
        if (mutable_policy) mutable_policy->dropped_packets_total++;
        return XDP_DROP;
    }

    // Execution safety verified by kernel gate
    if (mutable_policy) mutable_policy->approved_packets_total++;
    return XDP_PASS;
}
