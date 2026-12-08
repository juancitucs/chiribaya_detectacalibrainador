extends RefCounted
class_name PythonBridge

## Envia ordenes de acto y calibracion al proceso de Python (ar_fusionado.py) por UDP 9998.
## Python acepta "1"/"ACTO_1", "2"/"ACTO_2" y "CALIB"/"SEND_CALIB".

const PORT: int = 9998
const HOST: String = "127.0.0.1"


static func send_act(act: int) -> void:
	var udp := PacketPeerUDP.new()
	udp.set_dest_address(HOST, PORT)
	udp.put_packet(str(act).to_utf8_buffer())
	udp.close()
