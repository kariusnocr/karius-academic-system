"""Package `karius_academic_system.sync` — Đồng bộ đa nền tảng & Nhật ký thao tác HLC/CRDT (ADR-03)."""

from karius_academic_system.sync.hlc_crdt import HLCTimestamp, HybridLogicalClock, SyncOplogEngine

__all__ = ["HLCTimestamp", "HybridLogicalClock", "SyncOplogEngine"]

