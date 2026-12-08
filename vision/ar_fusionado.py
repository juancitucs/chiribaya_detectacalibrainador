"""AR pipeline entry point."""

from __future__ import annotations

import argparse
import socket
import sys
import time
from pathlib import Path

import cv2
import mediapipe as mp
import numpy as np

from ar_vision.calibration import send_calibration_udp
from ar_vision.camera import (
    CameraInfo,
    discover_cameras,
    open_camera,
    prepare_clean_frame,
    prompt_camera_choice,
)
from ar_vision.config import (
    DEFAULT_CALIB_PORT,
    DEFAULT_CAMERA_INDEX,
    DEFAULT_FPS,
    DEFAULT_GODOT_IP,
    DEFAULT_GODOT_PORT,
    DEFAULT_HEIGHT,
    DEFAULT_LISTEN_PORT,
    DEFAULT_MODEL_PATH,
    DEFAULT_PERSON_SHM_RAW,
    DEFAULT_SEG_SHM_RAW,
    DEFAULT_SHM_RAW,
    DEFAULT_WIDTH,
    DEFAULT_ZONE_LENGTH_M,
    DEFAULT_ZONE_WIDTH_M,
    MAP_SIZE,
    PERSON_CANVAS,
    POSE_COLORS,
    STATE_BOTH_HANDS_UP,
    STATE_CROUCHING,
    STATE_HAND_RAISED,
    STATE_IDLE,
    STATE_WAVING,
)
from ar_vision.network import poll_udp_commands, send_udp_payload
from ar_vision.pose import (
    create_landmarker,
    ensure_model,
    get_body_state,
    get_foot_pos,
    track_pose,
)
from ar_vision.segmentation import (
    build_cutout_rgba,
    build_person_canvas,
    write_shm_frame,
)
from ar_vision.ui import (
    UnifiedARState,
    create_minimap,
    draw_calibration_ui,
    draw_stick_figure,
    prompt_zone_size,
)


def _select_initial_camera(
    args: argparse.Namespace, cameras: list[CameraInfo]
) -> tuple[int, list[CameraInfo]]:
    if args.camera is not None:
        return args.camera, cameras

    available_ids = [c.index for c in cameras if c.active]
    external_ids = [idx for idx in available_ids if idx != 0]
    if DEFAULT_CAMERA_INDEX in available_ids:
        default_cam = DEFAULT_CAMERA_INDEX
    elif external_ids:
        default_cam = external_ids[0]
    elif 0 in available_ids:
        default_cam = 0
    elif available_ids:
        default_cam = available_ids[0]
    else:
        default_cam = DEFAULT_CAMERA_INDEX

    if not args.no_ask_camera and not args.headless and cameras:
        return prompt_camera_choice(
            cameras,
            default_cam,
            args.width,
            args.height,
            args.fps,
            use_mjpg=not args.no_mjpg,
        )
    return default_cam, cameras


def _handle_camera_switch(
    cap: cv2.VideoCapture, ui: UnifiedARState, args: argparse.Namespace
) -> tuple[cv2.VideoCapture, np.ndarray | None]:
    ui.pending_switch_camera = None
    ui.cameras = discover_cameras(
        target_width=args.width,
        target_height=args.height,
        target_fps=args.fps,
        use_mjpg=not args.no_mjpg,
    )
    active_ids = [c.index for c in ui.cameras if c.active]
    inactive_cams = [c for c in ui.cameras if not c.active]

    if len(active_ids) <= 1:
        if inactive_cams:
            names = ", ".join(f"[{c.index}] {c.name}" for c in inactive_cams)
            ui.set_status(f"Solo 1 cam activa; {names} sin emisor de video aun")
        else:
            ui.set_status(f"Solo hay 1 camara activa (CAM {ui.camera_index})")
        return cap, None

    if ui.camera_index in active_ids:
        pos = active_ids.index(ui.camera_index)
        target_idx = active_ids[(pos + 1) % len(active_ids)]
    else:
        target_idx = active_ids[0]

    new_cap = open_camera(
        camera_index=target_idx,
        width=args.width,
        height=args.height,
        fps=args.fps,
        use_mjpg=not args.no_mjpg,
    )
    ok_new = new_cap.isOpened()
    test_ret, test_frame = new_cap.read() if ok_new else (False, None)
    if ok_new and test_ret and test_frame is not None:
        cap.release()
        ui.camera_index = target_idx
        cam_info = next((c for c in ui.cameras if c.index == target_idx), None)
        cam_name = cam_info.name if cam_info else f"Camara {target_idx}"
        ui.set_status(
            f"Camara [{target_idx}] {cam_name} ({test_frame.shape[1]}x{test_frame.shape[0]})"
        )
        return new_cap, test_frame

    new_cap.release()
    ui.set_status(f"Camara {target_idx} sin senal (emisor conectado?)")
    return cap, None


def _process_detections(
    result: object,
    ui: UnifiedARState,
    args: argparse.Namespace,
    tracked_poses: dict[int, tuple[float, float]],
    display_frame: np.ndarray | None,
    minimap: np.ndarray | None,
) -> tuple[list[dict], list[int]]:
    poses_payload: list[dict] = []
    assigned_pids: set[int] = set()
    in_zone_indices: list[int] = []

    pose_landmarks = getattr(result, "pose_landmarks", None)
    if pose_landmarks:
        for idx, landmarks in enumerate(pose_landmarks):
            color = POSE_COLORS[idx % len(POSE_COLORS)]
            state, hand_raised = get_body_state(landmarks)
            feet_px = get_foot_pos(landmarks, args.width, args.height)

            if display_frame is not None and ui.show_interface:
                draw_stick_figure(display_frame, landmarks, color)

            pose_data: dict = {
                "id": idx,
                "state": state,
                "hand_raised": hand_raised,
                "in_zone": False,
            }

            if feet_px is not None:
                fx, fy = feet_px
                map_coords = ui.pixel_to_map(float(fx), float(fy))
                pose_data["feet_px"] = [fx, fy]
                pose_data["feet_norm"] = [
                    round(fx / float(args.width), 4),
                    round(fy / float(args.height), 4),
                ]

                if display_frame is not None and ui.show_interface:
                    cv2.circle(display_frame, (fx, fy), 6, color, -1)

                if map_coords is not None:
                    pct_x, pct_z = ui.map_to_pct(*map_coords)
                    pid, smoothed = track_pose(
                        pct_x, pct_z, tracked_poses, assigned_pids
                    )
                    if pid is not None:
                        pose_data["id"] = pid
                    pose_data["in_zone"] = True
                    pose_data["zone_pct"] = [
                        round(smoothed[0], 2),
                        round(smoothed[1], 2),
                    ]
                    if ui.zone_filter:
                        in_zone_indices.append(idx)

                    if minimap is not None:
                        mx = int(smoothed[0] / 100.0 * MAP_SIZE) + 10
                        my = int(smoothed[1] / 100.0 * MAP_SIZE) + 30
                        cv2.circle(minimap, (mx, my), 8, color, -1)

                    if display_frame is not None and ui.show_interface:
                        cv2.putText(
                            display_frame,
                            f"ID{pose_data['id']} {state.upper()}",
                            (fx - 30, fy - 18),
                            cv2.FONT_HERSHEY_SIMPLEX,
                            0.45,
                            color,
                            2,
                            cv2.LINE_AA,
                        )

            if not ui.zone_filter:
                in_zone_indices.append(idx)

            poses_payload.append(pose_data)

    for pid in list(tracked_poses.keys()):
        if pid not in assigned_pids:
            del tracked_poses[pid]

    for sim_pid, person in ui.simulated_persons.items():
        poses_payload.append(
            {
                "id": sim_pid,
                "state": person["state"],
                "hand_raised": person["state"]
                in (STATE_HAND_RAISED, STATE_BOTH_HANDS_UP),
                "in_zone": True,
                "zone_pct": [round(person["x"], 2), round(person["z"], 2)],
                "simulated": True,
            }
        )

    return poses_payload, in_zone_indices


def _write_shm_outputs(
    clean_frame: np.ndarray,
    segmentation_masks: list | None,
    ui: UnifiedARState,
    args: argparse.Namespace,
    in_zone_indices: list[int],
    shm_paths: tuple[tuple[Path | None, Path | None], ...],
) -> dict | None:
    (shm_raw, shm_tmp), (seg_shm_raw, seg_shm_tmp), (person_shm_raw, person_shm_tmp) = (
        shm_paths
    )
    if (
        (shm_raw is None or shm_tmp is None)
        and (seg_shm_raw is None or seg_shm_tmp is None)
        and (person_shm_raw is None or person_shm_tmp is None)
    ):
        return None

    rgba_full = cv2.cvtColor(clean_frame, cv2.COLOR_BGR2RGBA)
    need_cutout = (
        (ui.acto == 2) or (seg_shm_raw is not None) or (person_shm_raw is not None)
    )
    rgba_cutout = (
        build_cutout_rgba(
            rgba_full=rgba_full,
            segmentation_masks=segmentation_masks,
            allowed_indices=in_zone_indices,
            threshold=args.threshold,
            feather_px=args.feather,
        )
        if need_cutout
        else None
    )

    if shm_raw is not None and shm_tmp is not None:
        out_frame = rgba_full if ui.acto == 1 else rgba_cutout
        if out_frame is not None:
            write_shm_frame(out_frame, shm_raw, shm_tmp)
    if seg_shm_raw is not None and seg_shm_tmp is not None and rgba_cutout is not None:
        write_shm_frame(rgba_cutout, seg_shm_raw, seg_shm_tmp)

    person_meta: dict | None = None
    if ui.acto == 2 and rgba_cutout is not None:
        canvas, person_meta = build_person_canvas(rgba_cutout)
        if person_shm_raw is not None and person_shm_tmp is not None:
            write_shm_frame(canvas, person_shm_raw, person_shm_tmp)

    return person_meta


def _handle_keypress(key: int, ui: UnifiedARState) -> bool:
    """Process one OpenCV key code. Return False to quit."""
    if key != 255 and ui.handle_edit_key(key):
        return True
    if key in (27, ord("q"), ord("Q")):
        return False
    if key in (ord("h"), ord("H")):
        ui.show_interface = not ui.show_interface
    elif key in (ord("a"), ord("A")):
        ui.acto = 2 if ui.acto == 1 else 1
        print(f"Cambio manual a ACTO {ui.acto}")
    elif key in (ord("z"), ord("Z")):
        ui.zone_filter = not ui.zone_filter
        modo = "SOLO AREA" if ui.zone_filter else "TODOS"
        print(f"Filtro de zona: {modo}")
    elif key in (ord("s"), ord("S")):
        ui.request_send_calibration()
    elif key in (ord("r"), ord("R")):
        ui.clear_points_for_recalibration()
    elif key in (ord("t"), ord("T")):
        ui.reset_default_points()
        ui.set_status("Trapecio restaurado a valores por defecto")
    elif key in (ord("w"), ord("W")):
        ui.start_edit_field("width")
    elif key in (ord("l"), ord("L")):
        ui.start_edit_field("length")
    elif key in (ord("f"), ord("F")):
        ui.reset_auto_focal()
    elif key in (ord("c"), ord("C")):
        ui.request_switch_next_camera()
    elif key in (ord("+"), ord("=")):
        ui.adjust_focal(1.02)
    elif key in (ord("-"), ord("_")):
        ui.adjust_focal(0.98)
    elif key == ord("1"):
        ui.set_selected_state(STATE_IDLE)
    elif key == ord("2"):
        ui.set_selected_state(STATE_HAND_RAISED)
    elif key == ord("3"):
        ui.set_selected_state(STATE_BOTH_HANDS_UP)
    elif key == ord("4"):
        ui.set_selected_state(STATE_CROUCHING)
    elif key == ord("5"):
        ui.set_selected_state(STATE_WAVING)
    elif key in (ord("d"), ord("D"), 127):
        ui.delete_selected_simulated()
    return True


def _resolve_shm_pair(disabled: bool, path: Path) -> tuple[Path | None, Path | None]:
    if disabled:
        return None, None
    return path, path.with_suffix(".tmp")


def run(args: argparse.Namespace) -> int:
    zone_width_m = (
        args.zone_width if args.zone_width is not None else DEFAULT_ZONE_WIDTH_M
    )
    zone_length_m = (
        args.zone_length if args.zone_length is not None else DEFAULT_ZONE_LENGTH_M
    )
    should_ask = (
        not args.no_ask_zone
        and not args.headless
        and args.zone_width is None
        and args.zone_length is None
    )
    if should_ask:
        zone_width_m, zone_length_m = prompt_zone_size(zone_width_m, zone_length_m)

    cameras = discover_cameras(
        target_width=args.width,
        target_height=args.height,
        target_fps=args.fps,
        use_mjpg=not args.no_mjpg,
    )
    camera_index, cameras = _select_initial_camera(args, cameras)
    model_path = ensure_model(args.model)

    cap = open_camera(
        camera_index=camera_index,
        width=args.width,
        height=args.height,
        fps=args.fps,
        use_mjpg=not args.no_mjpg,
    )
    if not cap.isOpened():
        print(
            f"Error: no se pudo abrir la camara (indice {camera_index}).",
            file=sys.stderr,
        )
        return 1

    recv_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    recv_sock.bind(("0.0.0.0", args.listen_port))
    recv_sock.setblocking(False)

    send_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    calib_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    godot_addr = (args.godot_ip, args.godot_port)
    calib_addr = (args.godot_ip, args.calib_port)

    shm_paths = (
        _resolve_shm_pair(args.no_shm, args.shm_path),
        _resolve_shm_pair(args.no_seg_shm, args.seg_shm_path),
        _resolve_shm_pair(args.no_person_shm, args.person_shm_path),
    )

    ui = UnifiedARState(
        args.width,
        args.height,
        zone_width_m=zone_width_m,
        zone_length_m=zone_length_m,
        initial_acto=args.acto,
        zone_filter=not args.no_zone_filter,
        start_empty_calib=not args.default_calib,
        cameras=cameras,
        camera_index=camera_index,
    )
    window_name = "AR Fusionado - Calibracion y Deteccion"
    if not args.headless:
        cv2.namedWindow(window_name)
        cv2.setMouseCallback(window_name, ui.on_mouse)

    tracked_poses: dict[int, tuple[float, float]] = {}
    start_ns = time.monotonic_ns()
    last_ts_ms = 0

    print(f"Modelo: {model_path}")
    print(f"Zona fisica: {zone_width_m:.2f}m x {zone_length_m:.2f}m")
    print(
        f"Escuchando ordenes UDP en 0.0.0.0:{args.listen_port} ('1'/'ACTO_1', '2'/'ACTO_2', 'CALIB')"
    )
    print(f"Poses ({args.udp_format.upper()}) -> {godot_addr[0]}:{godot_addr[1]}")
    print(f"Calibracion 3D (boton ENVIAR CALIB o [S]) -> {calib_addr[0]}:{calib_addr[1]}")
    if shm_paths[0][0] is not None:
        print(f"SHM frame: {args.width}x{args.height} RGBA en {shm_paths[0][0]}")
    if shm_paths[1][0] is not None:
        print(f"SHM segmentado: {args.width}x{args.height} RGBA en {shm_paths[1][0]}")
    if shm_paths[2][0] is not None:
        print(f"SHM recorte Acto 2: {PERSON_CANVAS}x{PERSON_CANVAS} RGBA en {shm_paths[2][0]}")

    try:
        with create_landmarker(model_path, num_poses=args.num_poses) as landmarker:
            while cap.isOpened():
                poll_udp_commands(recv_sock, ui)

                reused_frame = None
                if ui.pending_switch_camera is not None:
                    cap, reused_frame = _handle_camera_switch(cap, ui, args)

                ret, frame = (
                    (True, reused_frame) if reused_frame is not None else cap.read()
                )
                if not ret:
                    break

                clean_frame = prepare_clean_frame(
                    frame,
                    width=args.width,
                    height=args.height,
                    flip=not args.no_flip,
                )
                rgb = cv2.cvtColor(clean_frame, cv2.COLOR_BGR2RGB)
                mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)

                now_ms = (time.monotonic_ns() - start_ns) // 1_000_000
                if now_ms <= last_ts_ms:
                    now_ms = last_ts_ms + 1
                last_ts_ms = now_ms

                result = landmarker.detect_for_video(mp_image, now_ms)

                display_frame = clean_frame.copy() if not args.headless else None
                minimap = create_minimap() if not args.headless else None

                poses_payload, in_zone_indices = _process_detections(
                    result, ui, args, tracked_poses, display_frame, minimap
                )

                person_meta = _write_shm_outputs(
                    clean_frame,
                    result.segmentation_masks,
                    ui,
                    args,
                    in_zone_indices,
                    shm_paths,
                )

                send_udp_payload(
                    send_sock,
                    godot_addr,
                    ui.acto,
                    poses_payload,
                    args.udp_format,
                    person_meta=person_meta,
                )

                should_send_calib = ui.pending_send_calib or (
                    args.auto_send_calib and ui.calib_dirty and ui.calib_data is not None
                )
                if should_send_calib and ui.calib_data is not None:
                    send_calibration_udp(
                        calib_sock,
                        calib_addr,
                        ui.calib_data,
                        ui.zone_width_m,
                        ui.zone_length_m,
                    )
                    ui.mark_calibration_sent()
                else:
                    ui.pending_send_calib = False

                if display_frame is not None and minimap is not None:
                    draw_calibration_ui(display_frame, minimap, ui)
                    cv2.imshow(window_name, display_frame)
                    if not _handle_keypress(cv2.waitKey(1) & 0xFF, ui):
                        break

    except KeyboardInterrupt:
        print("\nDetenido por el usuario.")
    finally:
        cap.release()
        if not args.headless:
            cv2.destroyAllWindows()
        recv_sock.close()
        send_sock.close()
        calib_sock.close()
        for raw_path, tmp_path in shm_paths:
            if tmp_path is not None:
                tmp_path.unlink(missing_ok=True)
            if raw_path is not None:
                raw_path.unlink(missing_ok=True)

    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "AR Fusionado: calibracion 3D de camara (FOV/Pos/Rot) + zona de suelo + "
            "PoseLandmarker + segmentacion RGBA en /dev/shm + UDP para Godot."
        )
    )
    parser.add_argument(
        "--camera",
        type=int,
        default=None,
        help="Indice de camara OpenCV (si se omite, abre el picker de camara).",
    )
    parser.add_argument(
        "--no-ask-camera",
        action="store_true",
        help="No preguntar por consola la camara al iniciar (usa la detectada por defecto).",
    )
    parser.add_argument(
        "--width",
        type=int,
        default=DEFAULT_WIDTH,
        help=f"Ancho del frame (por defecto {DEFAULT_WIDTH}).",
    )
    parser.add_argument(
        "--height",
        type=int,
        default=DEFAULT_HEIGHT,
        help=f"Alto del frame (por defecto {DEFAULT_HEIGHT}).",
    )
    parser.add_argument(
        "--fps",
        type=int,
        default=DEFAULT_FPS,
        help=f"FPS objetivo de la camara (por defecto {DEFAULT_FPS}).",
    )
    parser.add_argument(
        "--no-mjpg",
        action="store_true",
        help="No forzar formato MJPG al abrir la camara.",
    )
    parser.add_argument(
        "--zone-width",
        type=float,
        default=None,
        help=f"Ancho fisico del rectangulo en metros (por defecto {DEFAULT_ZONE_WIDTH_M}).",
    )
    parser.add_argument(
        "--zone-length",
        type=float,
        default=None,
        help=f"Largo fisico del rectangulo en metros (por defecto {DEFAULT_ZONE_LENGTH_M}).",
    )
    parser.add_argument(
        "--no-ask-zone",
        action="store_true",
        help="No solicitar medidas del rectangulo por consola al iniciar.",
    )
    parser.add_argument(
        "--default-calib",
        action="store_true",
        help="Iniciar con el trapecio por defecto en vez del picker interactivo.",
    )
    parser.add_argument(
        "--auto-send-calib",
        action="store_true",
        help="Enviar calibracion automaticamente cada vez que cambien las esquinas.",
    )
    parser.add_argument(
        "--num-poses",
        type=int,
        default=5,
        help="Numero maximo de personas a detectar (por defecto 5).",
    )
    parser.add_argument(
        "--acto",
        type=int,
        choices=(1, 2),
        default=1,
        help="Acto inicial: 1=camara normal, 2=recorte en zona (por defecto 1).",
    )
    parser.add_argument(
        "-t",
        "--threshold",
        type=float,
        default=0.5,
        help="Umbral de confianza de la mascara (por defecto 0.5).",
    )
    parser.add_argument(
        "--feather",
        type=int,
        default=3,
        help="Suavizado de bordes en pixeles (0 desactiva, por defecto 3).",
    )
    parser.add_argument(
        "--shm-path",
        type=Path,
        default=DEFAULT_SHM_RAW,
        help=f"Ruta en /dev/shm (por defecto {DEFAULT_SHM_RAW}).",
    )
    parser.add_argument(
        "--no-shm", action="store_true", help="Desactiva la escritura en /dev/shm."
    )
    parser.add_argument(
        "--seg-shm-path",
        type=Path,
        default=DEFAULT_SEG_SHM_RAW,
        help=f"Ruta en /dev/shm para el recorte Sprite3D (por defecto {DEFAULT_SEG_SHM_RAW}).",
    )
    parser.add_argument(
        "--no-seg-shm",
        action="store_true",
        help="Desactiva la escritura del recorte segmentado en /dev/shm/ar_seg.raw.",
    )
    parser.add_argument(
        "--person-shm-path",
        type=Path,
        default=DEFAULT_PERSON_SHM_RAW,
        help=f"Ruta en /dev/shm para el recorte del Acto 2 (por defecto {DEFAULT_PERSON_SHM_RAW}).",
    )
    parser.add_argument(
        "--no-person-shm",
        action="store_true",
        help="Desactiva la escritura del recorte del Acto 2 en /dev/shm/ar_person.raw.",
    )
    parser.add_argument(
        "--no-flip",
        action="store_true",
        help="Desactiva el espejo horizontal de la camara.",
    )
    parser.add_argument(
        "--no-zone-filter",
        action="store_true",
        help="Desactiva el filtro de area de activacion y segmenta a todas las personas.",
    )
    parser.add_argument(
        "--headless",
        action="store_true",
        help="Ejecuta sin ventana de calibracion OpenCV.",
    )
    parser.add_argument(
        "--godot-ip",
        default=DEFAULT_GODOT_IP,
        help=f"IP destino de Godot (por defecto {DEFAULT_GODOT_IP}).",
    )
    parser.add_argument(
        "--godot-port",
        type=int,
        default=DEFAULT_GODOT_PORT,
        help=f"Puerto UDP destino para poses en Godot (por defecto {DEFAULT_GODOT_PORT}).",
    )
    parser.add_argument(
        "--calib-port",
        type=int,
        default=DEFAULT_CALIB_PORT,
        help=f"Puerto UDP destino para calibracion 3D en Godot (por defecto {DEFAULT_CALIB_PORT}).",
    )
    parser.add_argument(
        "--listen-port",
        type=int,
        default=DEFAULT_LISTEN_PORT,
        help=f"Puerto UDP para recibir ordenes de Godot (por defecto {DEFAULT_LISTEN_PORT}).",
    )
    parser.add_argument(
        "--udp-format",
        choices=("json", "binary"),
        default="json",
        help="Formato UDP saliente hacia Godot (por defecto json).",
    )
    parser.add_argument(
        "--model",
        type=Path,
        default=DEFAULT_MODEL_PATH,
        help=f"Ruta del modelo .task (por defecto {DEFAULT_MODEL_PATH}).",
    )
    return parser.parse_args()


if __name__ == "__main__":
    raise SystemExit(run(parse_args()))
