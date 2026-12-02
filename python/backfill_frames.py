"""从已有 PCAPNG 补回上载帧到历史运行的 frames.json。

旧版本采集时，上载流量已经写入 PCAPNG，但页面索引只保存了运行 / IO 帧。
本脚本从 PCAPNG 解析 UMAS（Modbus/TCP 功能码 0x5A）请求/应答，
补到 frames.json 和 manifest.json 的流量统计中。

用法::

    python python/backfill_frames.py --root data/traffic
    python python/backfill_frames.py --run-dir data/traffic/<运行目录>
    python python/backfill_frames.py --root data/traffic --dry-run
"""

from __future__ import annotations

import argparse
import json
import os
import struct
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from plc_runner import make_frame  # noqa: E402


def read_packets(path: str):
    """读取 PCAPNG 中的 Ethernet 包，返回 (时间戳, 原始帧)。"""
    data = open(path, "rb").read()
    pos = 0
    while pos + 12 <= len(data):
        block_type, total = struct.unpack_from("<II", data, pos)
        if total < 12 or pos + total > len(data):
            break
        body = data[pos + 8:pos + total - 4]
        if block_type == 6:                       # Enhanced Packet Block
            _iface, ts_high, ts_low, cap_len, _orig = struct.unpack_from("<IIIII", body, 0)
            timestamp = ((ts_high << 32) | ts_low) / 1_000_000
            yield timestamp, body[20:20 + cap_len]
        pos += total


def parse_tcp(frame: bytes):
    if len(frame) < 34 or struct.unpack_from(">H", frame, 12)[0] != 0x0800:
        return None
    ip = frame[14:]
    ihl = (ip[0] & 0x0F) * 4
    if ip[9] != 6 or len(ip) < ihl + 20:
        return None
    src_ip = ".".join(str(part) for part in ip[12:16])
    dst_ip = ".".join(str(part) for part in ip[16:20])
    tcp = ip[ihl:]
    sport, dport = struct.unpack_from(">HH", tcp, 0)
    offset = (tcp[12] >> 4) * 4
    return src_ip, dst_ip, sport, dport, tcp[offset:]


def mbap_messages(payload: bytes):
    """把一段 TCP 载荷切成 MBAP 消息，返回 (TID, 完整报文, UMAS PDU)。"""
    offset = 0
    while offset + 7 <= len(payload):
        tid, _pid, length, _unit = struct.unpack_from(">HHHB", payload, offset)
        if length < 2 or offset + 6 + length > len(payload):
            break
        full = payload[offset:offset + 6 + length]
        pdu = payload[offset + 7:offset + 6 + length]
        yield tid, full, pdu
        offset += 6 + length


def upload_frames(pcap_path: str) -> list[dict]:
    pairs: dict[int, dict] = {}
    for timestamp, frame in read_packets(pcap_path):
        parsed = parse_tcp(frame)
        if not parsed:
            continue
        src_ip, dst_ip, sport, dport, payload = parsed
        for tid, full, pdu in mbap_messages(payload):
            if not pdu or pdu[0] != 0x5A:
                continue
            side = "tx" if dport == 502 else ("rx" if sport == 502 else "")
            if not side:
                continue
            pairs.setdefault(tid, {})[side] = (
                timestamp, src_ip, dst_ip, sport, dport, full, pdu,
            )

    frames: list[dict] = []
    for tid in sorted(pairs):
        pair = pairs[tid]
        if "tx" not in pair:
            continue
        request = pair["tx"]
        response = pair.get("rx")
        req_pdu = request[6]
        function = req_pdu[2] if len(req_pdu) > 2 else -1
        record_index = struct.unpack_from("<H", req_pdu, 5)[0] \
            if function == 0x34 and len(req_pdu) >= 7 else None

        def build(direction: str, item) -> dict:
            timestamp, src_ip, dst_ip, sport, dport, full, pdu = item
            if function == 0x10:
                summary = f"会话号 0x{pdu[3]:02X}" if direction == "response" \
                    and len(pdu) > 3 else "建立 UMAS 会话"
            elif function == 0x33:
                total = struct.unpack_from("<I", pdu, 5)[0] if direction == "response" \
                    and len(pdu) >= 9 else 0
                summary = f"总长 {total:,} 字节" if direction == "response" \
                    else "读取应用总长度"
            elif function == 0x34:
                if direction == "request":
                    summary = f"读取记录 {record_index}"
                else:
                    length = struct.unpack_from("<H", pdu, 5)[0] if len(pdu) >= 7 else 0
                    summary = f"记录 {record_index}，{length:,} 字节"
            elif function == 0x35:
                summary = "结束会话" if direction == "request" else "结束确认"
            else:
                summary = f"UMAS 0x{function:02X}"
            return make_frame(
                0, timestamp, direction, "upload", "UMAS",
                f"0x{function:02X}", summary, full,
                recordIndex=record_index,
                source=f"{src_ip}:{sport}",
                destination=f"{dst_ip}:{dport}",
            )

        frames.append(build("request", request))
        if response:
            frames.append(build("response", response))

    frames.sort(key=lambda item: item["time"])
    return frames


def write_json(path: str, value: dict) -> None:
    temp = path + ".tmp"
    with open(temp, "w", encoding="utf-8") as fh:
        json.dump(value, fh, ensure_ascii=False, indent=2)
    for attempt in range(20):
        try:
            os.replace(temp, path)
            return
        except PermissionError:
            if attempt == 19:
                raise
            time.sleep(0.1)


def backfill_run(run_dir: str, dry_run: bool) -> tuple[int, str]:
    frames_path = os.path.join(run_dir, "流量", "frames.json")
    pcap_path = os.path.join(run_dir, "流量", "采集流量.pcapng")
    if not os.path.exists(frames_path):
        return 0, "没有 frames.json"
    if not os.path.exists(pcap_path):
        return 0, "没有 PCAPNG"

    traffic = json.load(open(frames_path, encoding="utf-8"))
    existing = traffic.get("frames") or []
    if any(frame.get("category") == "upload" for frame in existing):
        return 0, "已有上载帧"

    added = upload_frames(pcap_path)
    if not added:
        return 0, "PCAPNG 中没有 UMAS 上载帧"

    all_frames = added + existing
    for index, frame in enumerate(all_frames, 1):
        frame["index"] = index

    def stats_for(category: str) -> dict:
        items = [frame for frame in all_frames if frame.get("category") == category]
        return {"frames": len(items), "bytes": sum(int(frame.get("bytes", 0)) for frame in items)}

    old_stats = traffic.get("stats") or {}
    traffic["frames"] = all_frames
    traffic["stats"] = {
        **old_stats,
        "frames": len(all_frames),
        "bytes": sum(int(frame.get("bytes", 0)) for frame in all_frames),
        "upload": stats_for("upload"),
        "runtime": stats_for("runtime"),
        "io": stats_for("io"),
    }

    manifest_path = os.path.join(run_dir, "manifest.json")
    manifest = None
    if os.path.exists(manifest_path):
        manifest = json.load(open(manifest_path, encoding="utf-8"))
        traffic_manifest = manifest.get("traffic") or {}
        traffic_manifest.update(traffic["stats"])
        manifest["traffic"] = traffic_manifest

    if not dry_run:
        write_json(frames_path, traffic)
        if manifest is not None:
            write_json(manifest_path, manifest)

    return len(added), "待补" if dry_run else "已补"


def main() -> int:
    parser = argparse.ArgumentParser(description="从 PCAPNG 补回历史运行的上载帧")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--run-dir", help="单个运行目录")
    group.add_argument("--root", help="运行目录根，例如 data/traffic")
    parser.add_argument("--dry-run", action="store_true", help="只统计，不写文件")
    args = parser.parse_args()

    if args.run_dir:
        runs = [args.run_dir]
    else:
        runs = [
            os.path.join(args.root, name)
            for name in sorted(os.listdir(args.root))
            if os.path.isdir(os.path.join(args.root, name)) and not name.startswith(".")
        ]

    total_added = 0
    for run_dir in runs:
        try:
            added, message = backfill_run(run_dir, args.dry_run)
        except Exception as exc:  # noqa: BLE001 - 单个运行失败不阻塞其它运行
            print(f"{os.path.basename(run_dir)}: 失败：{exc}")
            continue
        if added or message not in ("已有上载帧",):
            print(f"{os.path.basename(run_dir)}: {message}，上载帧 {added}")
        total_added += added

    print(f"完成：共补 {total_added} 个上载帧")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
