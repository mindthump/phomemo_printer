import CoreBluetooth
import UIKit

// Port of _send_ble in phomemo_cli.py. These constants were tuned on real
// hardware with the CLI; don't change them without a printer to test on.
private let namePrefixes = ["Mr.in_M02", "M02"]
private let serviceUUID = CBUUID(string: "FF00")
private let writeUUID = CBUUID(string: "FF02")
private let notifyUUID = CBUUID(string: "FF03")  // status: paper/cover/heat
private let maxChunk = 128
private let paceNs: UInt64 = 20_000_000  // 20 ms between writes
private let scanTimeout: TimeInterval = 10
private let settleSeconds = 2.0  // printer drops the job if we disconnect too soon
// The M02 has a small buffer and no flow control over BLE: never get more than
// leadRows ahead of an estimated print rate, and stay connected until done.
private let rowsPerSecond = 80.0
private let leadRows = 256.0

@MainActor
private func keepAwake(_ on: Bool) {
    #if !APP_EXTENSION  // UIApplication.shared is unavailable in the Share extension
    UIApplication.shared.isIdleTimerDisabled = on
    #endif
}

@MainActor
final class Printer: NSObject, ObservableObject {
    @Published var status = "Idle"
    @Published var busy = false

    private var central: CBCentralManager!
    private var peripheral: CBPeripheral?
    private var payload: Data?

    override init() {
        super.init()
        central = CBCentralManager(delegate: self, queue: .main)
    }

    func print(_ data: Data) {
        guard !busy else { return }
        payload = data
        busy = true
        keepAwake(true)  // a locked screen can drop the link mid-print
        if central.state == .poweredOn { scan() } else { status = "Waiting for Bluetooth…" }
    }

    private func scan() {
        status = "Scanning for M02…"
        // No service filter: the M02 may not advertise ff00.
        central.scanForPeripherals(withServices: nil)
        Task {
            try? await Task.sleep(nanoseconds: UInt64(scanTimeout * 1e9))
            if central.isScanning { finish("M02 not found. Is it on and in range?") }
        }
    }

    private func finish(_ message: String) {
        central.stopScan()
        if let p = peripheral { central.cancelPeripheralConnection(p) }
        peripheral = nil
        payload = nil
        busy = false
        status = message
        keepAwake(false)
    }

    private func send(_ data: Data, to p: CBPeripheral, via ch: CBCharacteristic) async {
        let chunk = min(maxChunk, p.maximumWriteValueLength(for: .withoutResponse))
        let rows = Double(data.count) / Double(printWidth / 8)
        status = String(format: "Printing ~%.0f rows (about %.0f s)…", rows, rows / rowsPerSecond)
        let t0 = Date()
        var i = 0
        while i < data.count {
            guard peripheral === p else { return }  // disconnected; finish() already ran
            // shortcut: polls CoreBluetooth's flow-control flag; fine at 20 ms pacing.
            while !p.canSendWriteWithoutResponse { try? await Task.sleep(nanoseconds: 5_000_000) }
            let end = min(i + chunk, data.count)
            p.writeValue(data.subdata(in: i..<end), for: ch, type: .withoutResponse)
            i = end
            try? await Task.sleep(nanoseconds: paceNs)
            let ahead = (Double(i) / Double(printWidth / 8) - leadRows) / rowsPerSecond
                - Date().timeIntervalSince(t0)
            if ahead > 0 { try? await Task.sleep(nanoseconds: UInt64(ahead * 1e9)) }
        }
        let remaining = max(settleSeconds, rows / rowsPerSecond - Date().timeIntervalSince(t0) + settleSeconds)
        try? await Task.sleep(nanoseconds: UInt64(remaining * 1e9))
        if peripheral === p { finish(String(format: "Done (%.0f s)", Date().timeIntervalSince(t0))) }
    }
}

extension Printer: CBCentralManagerDelegate, CBPeripheralDelegate {
    nonisolated func centralManagerDidUpdateState(_ c: CBCentralManager) {
        MainActor.assumeIsolated {
            if c.state == .poweredOn, busy, peripheral == nil, !c.isScanning { scan() }
            if c.state == .unauthorized { status = "Bluetooth permission denied (Settings › Phomemo)" }
        }
    }

    nonisolated func centralManager(_ c: CBCentralManager, didDiscover p: CBPeripheral,
                                    advertisementData ad: [String: Any], rssi: NSNumber) {
        MainActor.assumeIsolated {
            let name = ad[CBAdvertisementDataLocalNameKey] as? String ?? p.name ?? ""
            guard peripheral == nil, namePrefixes.contains(where: name.hasPrefix) else { return }
            c.stopScan()
            peripheral = p
            p.delegate = self
            status = "Connecting to \(name)…"
            c.connect(p)
        }
    }

    nonisolated func centralManager(_ c: CBCentralManager, didConnect p: CBPeripheral) {
        p.discoverServices([serviceUUID])
    }

    nonisolated func centralManager(_ c: CBCentralManager, didFailToConnect p: CBPeripheral, error: Error?) {
        MainActor.assumeIsolated { finish("Couldn't connect: \(error?.localizedDescription ?? "unknown error")") }
    }

    nonisolated func centralManager(_ c: CBCentralManager, didDisconnectPeripheral p: CBPeripheral, error: Error?) {
        MainActor.assumeIsolated {
            if peripheral === p { finish("Printer disconnected: \(error?.localizedDescription ?? "")") }
        }
    }

    nonisolated func peripheral(_ p: CBPeripheral, didDiscoverServices error: Error?) {
        MainActor.assumeIsolated {
            guard let s = p.services?.first(where: { $0.uuid == serviceUUID }) else {
                return finish("Printer has no ff00 service")
            }
            p.discoverCharacteristics([writeUUID, notifyUUID], for: s)
        }
    }

    nonisolated func peripheral(_ p: CBPeripheral, didDiscoverCharacteristicsFor s: CBService, error: Error?) {
        MainActor.assumeIsolated {
            guard let write = s.characteristics?.first(where: { $0.uuid == writeUUID }), let data = payload else {
                return finish("Printer has no ff02 characteristic")
            }
            if let notify = s.characteristics?.first(where: { $0.uuid == notifyUUID }) {
                p.setNotifyValue(true, for: notify)
            }
            Task { await send(data, to: p, via: write) }
        }
    }

    nonisolated func peripheral(_ p: CBPeripheral, didUpdateValueFor ch: CBCharacteristic, error: Error?) {
        // "01 01" is a per-chunk ack; anything else (paper out, cover open, too hot) is worth showing.
        guard let v = ch.value, v != Data([0x01, 0x01]) else { return }
        let hex = v.map { String(format: "%02x", $0) }.joined(separator: " ")
        MainActor.assumeIsolated { status += "\nPrinter status: \(hex)" }
    }
}
