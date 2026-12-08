"""UDP command polling and pose payload sending."""

import json
import socket
import struct

from .config import STATE_TO_ID
from .ui import UnifiedARState

def poll_udp_commands(
    recv_sock: socket.socket, ui: UnifiedARState
) -> None:
    while True:
        try:
            data, _ = recv_sock.recvfrom(256)
        except (BlockingIOError, InterruptedError):
            break
        except OSError:
            break

        cmd = data.decode("utf-8", errors="ignore").strip().upper()
        if cmd in ("1", "ACTO_1", "ACTO1"):
            if ui.acto != 1:
                print("Cambio a ACTO 1 (camara completa)")
            ui.acto = 1
        elif cmd in ("2", "ACTO_2", "ACTO2"):
            if ui.acto != 2:
                print("Cambio a ACTO 2 (segmentando solo personas en zona)")
            ui.acto = 2
        elif cmd in ("CALIB", "SEND_CALIB"):
            ui.request_send_calibration()


def _safe_sendto(sock: socket.socket, data: bytes, addr: tuple[str, int]) -> None:
    try:
        sock.sendto(data, addr)
    except OSError:
        # El receptor (Godot) puede no estar escuchando todavia.
        pass


def send_udp_payload(
    send_sock: socket.socket,
    godot_addr: tuple[str, int],
    acto: int,
    poses_payload: list[dict],
    udp_format: str,
    person_meta: dict | None = None,
) -> None:
    if udp_format == "binary":
        for pose in poses_payload:
            if pose.get("in_zone") and "zone_pct" in pose:
                pct_x, pct_z = pose["zone_pct"]
                pid = float(pose["id"])
                state_id = float(STATE_TO_ID.get(pose["state"], 0))
                _safe_sendto(
                    send_sock,
                    struct.pack("ffff", float(pct_x), float(pct_z), pid, state_id),
                    godot_addr,
                )
        return

    payload: dict = {"acto": acto, "poses": poses_payload}
    if acto == 2 and person_meta is not None:
        payload["person"] = person_meta
    packet = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    _safe_sendto(send_sock, packet, godot_addr)
