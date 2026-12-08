import json
import math
import socket
import cv2
import numpy as np

GODOT_CALIB_IP = "127.0.0.1"
GODOT_CALIB_PORT = 9997

entrada = (
    input("Medidas del rectangulo en metros (ancho largo, ej: 2.0 1.5): ")
    .replace(",", " ")
    .split()
)
ANCHO_M = float(entrada[0]) if len(entrada) >= 1 else 2.0
LARGO_M = float(entrada[1]) if len(entrada) >= 2 else ANCHO_M
W, H = 1280, 720

puntos = []
idx_arrastre = -1
focal_px = None
datos_godot = None
recalcular = False


def mouse_cb(event, x, y, _flags, _param):
    global idx_arrastre, recalcular
    if event == cv2.EVENT_LBUTTONDOWN:
        for i, p in enumerate(puntos):
            if math.hypot(p[0] - x, p[1] - y) < 18:
                idx_arrastre = i
                return
        if len(puntos) < 4:
            puntos.append([x, y])
            if len(puntos) == 4:
                recalcular = True
    elif event == cv2.EVENT_MOUSEMOVE and idx_arrastre != -1:
        puntos[idx_arrastre] = [x, y]
        recalcular = True
    elif event == cv2.EVENT_LBUTTONUP:
        idx_arrastre = -1


def estimar_focal(pts_m, pts_px):
    c = pts_px.astype(np.float64).copy()
    c[:, 0] -= W / 2.0
    c[:, 1] -= H / 2.0
    Hm, _ = cv2.findHomography(pts_m, c)
    if Hm is None:
        return W * 0.85
    Hm /= Hm[2, 2]
    h1, h2 = Hm[:, 0], Hm[:, 1]
    pares = [
        (abs(h1[2] * h2[2]), -(h1[0] * h2[0] + h1[1] * h2[1]), h1[2] * h2[2]),
        (
            abs(h1[2] ** 2 - h2[2] ** 2),
            -((h1[0] ** 2 + h1[1] ** 2) - (h2[0] ** 2 + h2[1] ** 2)),
            h1[2] ** 2 - h2[2] ** 2,
        ),
    ]
    validos = [(w, math.sqrt(n / d)) for w, n, d in pares if w > 1e-7 and (n / d) > 0]
    if not validos:
        return W * 0.85
    validos.sort(reverse=True)
    f_min = (H / 2.0) / math.tan(math.radians(45.0))
    f_max = (H / 2.0) / math.tan(math.radians(15.0))
    return float(np.clip(validos[0][1], f_min, f_max))


def basis_a_euler_godot(R):
    pitch = math.asin(-max(-1.0, min(1.0, R[1, 2])))
    if math.cos(pitch) > 1e-6:
        yaw = math.atan2(R[0, 2], R[2, 2])
        roll = math.atan2(R[1, 0], R[1, 1])
    else:
        yaw = math.atan2(-R[2, 0], R[0, 0])
        roll = 0.0
    return (math.degrees(pitch), math.degrees(yaw), math.degrees(roll))


def calcular_godot(pts_px, f_px):
    hw, hd = ANCHO_M / 2.0, LARGO_M / 2.0
    pts_3d = np.array(
        [[-hw, hd, 0], [hw, hd, 0], [hw, -hd, 0], [-hw, -hd, 0]], dtype=np.float64
    )
    K = np.array([[f_px, 0, W / 2.0], [0, f_px, H / 2.0], [0, 0, 1]], dtype=np.float64)
    _, rvec, tvec = cv2.solvePnP(
        pts_3d, pts_px.astype(np.float64), K, np.zeros((4, 1)), flags=cv2.SOLVEPNP_IPPE
    )

    R_ippe, _ = cv2.Rodrigues(rvec)
    M = np.array([[1, 0, 0], [0, 0, 1], [0, -1, 0]], dtype=np.float64)
    R_cv = R_ippe @ M.T
    pos = -R_cv.T @ tvec.reshape(3)
    basis = R_cv.T @ np.diag([1.0, -1.0, -1.0])
    rot_deg = basis_a_euler_godot(basis)
    fov = math.degrees(2.0 * math.atan((H / 2.0) / f_px))

    caja = np.array(
        [
            [-hw, hd, 0],
            [hw, hd, 0],
            [hw, -hd, 0],
            [-hw, -hd, 0],
            [-hw, hd, 0.8],
            [hw, hd, 0.8],
            [hw, -hd, 0.8],
            [-hw, -hd, 0.8],
        ],
        dtype=np.float64,
    )
    proy, _ = cv2.projectPoints(caja, rvec, tvec, K, np.zeros((4, 1)))
    return {
        "fov": fov,
        "pos": pos,
        "rot": rot_deg,
        "caja": proy.reshape(-1, 2).astype(np.int32),
    }


# cap = cv2.VideoCapture(0)
cap = cv2.VideoCapture(2, cv2.CAP_V4L2)
sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
cv2.namedWindow("Calibrador Godot")
cv2.setMouseCallback("Calibrador Godot", mouse_cb)

hw, hd = ANCHO_M / 2.0, LARGO_M / 2.0
pts_plano = np.array([[-hw, hd], [hw, hd], [hw, -hd], [-hw, -hd]], dtype=np.float64)


def enviar_a_godot(datos):
    if datos is None:
        return
    p, r = datos["pos"], datos["rot"]
    payload = json.dumps(
        {
            "fov": round(float(datos["fov"]), 4),
            "pos": [
                round(float(p[0]), 4),
                round(float(p[1]), 4),
                round(float(p[2]), 4),
            ],
            "rot": [
                round(float(r[0]), 4),
                round(float(r[1]), 4),
                round(float(r[2]), 4),
            ],
            "zone_size": [ANCHO_M, LARGO_M],
        }
    ).encode("utf-8")
    sock.sendto(payload, (GODOT_CALIB_IP, GODOT_CALIB_PORT))


while cap.isOpened():
    ret, frame = cap.read()
    if not ret:
        break
    frame = cv2.flip(cv2.resize(frame, (W, H)), 1)

    if len(puntos) == 4 and recalcular:
        pts_np = np.array(puntos, dtype=np.float64)
        if focal_px is None:
            focal_px = estimar_focal(pts_plano, pts_np)
        datos_godot = calcular_godot(pts_np, focal_px)
        enviar_a_godot(datos_godot)
        recalcular = False

    if datos_godot is not None:
        c = datos_godot["caja"]
        cv2.polylines(frame, [c[:4]], True, (0, 255, 0), 2)
        cv2.polylines(frame, [c[4:]], True, (255, 255, 0), 2)
        for i in range(4):
            cv2.line(frame, tuple(c[i]), tuple(c[i + 4]), (0, 200, 255), 2)

        overlay = frame.copy()
        cv2.rectangle(overlay, (10, 10), (540, 145), (0, 0, 0), -1)
        cv2.addWeighted(overlay, 0.65, frame, 0.35, 0, frame)

        p, r, fov = datos_godot["pos"], datos_godot["rot"], datos_godot["fov"]
        lineas = [
            f"FOV (Keep Height): {fov:.2f}",
            f"Position (m): X={p[0]:.3f} | Y(Altura)={p[1]:.3f} | Z={p[2]:.3f}",
            f"Rotation (deg): X={r[0]:.2f} | Y={r[1]:.2f} | Z={r[2]:.2f}",
            "Arrastra puntos | +/- FOV | S enviar | R reiniciar | Q salir",
        ]
        for idx, txt in enumerate(lineas):
            color = (0, 255, 180) if idx < 3 else (200, 200, 200)
            cv2.putText(
                frame,
                txt,
                (20, 40 + idx * 30),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.62,
                color,
                2,
            )
    else:
        cv2.putText(
            frame,
            f"Clic en 4 esquinas ({len(puntos)}/4): Fondo-Izq, Fondo-Der, Frente-Der, Frente-Izq",
            (20, 40),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.65,
            (0, 255, 255),
            2,
        )

    for i, pt in enumerate(puntos):
        cv2.circle(frame, tuple(pt), 7, (0, 0, 255), -1)
        cv2.putText(
            frame,
            str(i + 1),
            (pt[0] + 10, pt[1] - 10),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.65,
            (255, 255, 255),
            2,
        )

    cv2.imshow("Calibrador Godot", frame)
    key = cv2.waitKey(1) & 0xFF
    if key in (27, ord("q")):
        break
    elif key == ord("r"):
        puntos.clear()
        focal_px = None
        datos_godot = None
    elif key in (ord("+"), ord("=")) and focal_px is not None:
        focal_px *= 1.02
        recalcular = True
    elif key == ord("-") and focal_px is not None:
        focal_px *= 0.98
        recalcular = True
    elif key in (ord("s"), ord("S")) and datos_godot is not None:
        enviar_a_godot(datos_godot)
        p, r, fov = datos_godot["pos"], datos_godot["rot"], datos_godot["fov"]
        print(
            f"[fov.py -> Godot] fov={fov:.3f} | "
            f"pos=Vector3({p[0]:.4f}, {p[1]:.4f}, {p[2]:.4f}) | "
            f"rot=Vector3({r[0]:.3f}, {r[1]:.3f}, {r[2]:.3f})"
        )

sock.close()
cap.release()
cv2.destroyAllWindows()
